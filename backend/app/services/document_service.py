"""Business logic for uploading, extracting, listing, and deleting PDF documents."""

from uuid import uuid4

from fastapi import UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.exceptions import AppException
from app.models.document import Document, DocumentChunk, DocumentPage
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document
from app.services.pdf_service import extract_pdf_content
from app.services.storage_service import (
    remove_file_if_exists,
    resolve_stored_document_path,
    save_upload_file_safely,
)
from app.services.vector_service import remove_vectors_from_index
from app.utils.file_security import validate_pdf_upload_metadata


async def upload_and_process_document(
    db: Session,
    upload_file: UploadFile,
    owner_id: str = "default",
    auto_index: bool = True,
    embedding_service: EmbeddingService | None = None,
) -> Document:
    """Validate, store, extract text/pages, persist metadata, and optionally index in FAISS."""
    safe_original_name = validate_pdf_upload_metadata(
        filename=upload_file.filename,
        content_type=upload_file.content_type,
    )
    document_id = str(uuid4())
    stored_info = await save_upload_file_safely(upload_file, document_id)

    try:
        extracted = extract_pdf_content(stored_info.absolute_path)

        document = Document(
            id=document_id,
            owner_id=owner_id,
            original_filename=safe_original_name,
            stored_filename=stored_info.stored_filename,
            file_path=stored_info.relative_path,
            mime_type="application/pdf",
            file_size=stored_info.file_size,
            page_count=extracted.page_count,
            extracted_char_count=extracted.extracted_char_count,
            processing_status="processed",
            embedding_status="pending",
            pdf_title=extracted.pdf_title,
            pdf_author=extracted.pdf_author,
            pages=[
                DocumentPage(
                    page_number=page.page_number,
                    content=page.content,
                    char_count=page.char_count,
                )
                for page in extracted.pages
            ],
        )

        db.add(document)
        db.commit()
        db.refresh(document)
    except AppException:
        db.rollback()
        remove_file_if_exists(stored_info.absolute_path)
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        remove_file_if_exists(stored_info.absolute_path)
        raise AppException(
            message="Failed to persist document metadata to the database.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc
    except Exception as exc:
        db.rollback()
        remove_file_if_exists(stored_info.absolute_path)
        raise AppException(
            message="An unexpected error occurred while processing the PDF.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="pdf_processing_error",
        ) from exc

    if auto_index and (embedding_service is not None or settings.is_gemini_configured):
        try:
            index_document(
                db=db,
                document_id=document.id,
                owner_id=owner_id,
                embedding_service=embedding_service,
            )
            db.refresh(document)
        except AppException:
            # Keep extracted document persisted with embedding_status='failed' so user can retry.
            db.refresh(document)

    return document


def list_documents(
    db: Session,
    owner_id: str = "default",
    search: str | None = None,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Document], int]:
    """Return paginated documents owned by owner_id ordered by most recent upload."""
    filters = [Document.owner_id == owner_id]
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(Document.original_filename.ilike(pattern))
    if status_filter and status_filter.strip():
        filters.append(Document.processing_status == status_filter.strip())

    count_stmt = select(func.count(Document.id)).where(*filters)
    total = int(db.execute(count_stmt).scalar_one())

    items_stmt = (
        select(Document)
        .where(*filters)
        .order_by(Document.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.execute(items_stmt).scalars().all())
    return items, total


def get_document_with_pages(
    db: Session,
    document_id: str,
    owner_id: str = "default",
) -> Document:
    """Fetch a single document with all extracted pages, or raise 404."""
    stmt = (
        select(Document)
        .options(selectinload(Document.pages))
        .where(Document.id == document_id, Document.owner_id == owner_id)
    )
    document = db.execute(stmt).scalar_one_or_none()
    if document is None:
        raise AppException(
            message=f"Document '{document_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="document_not_found",
        )
    return document


def get_document_file_path(
    db: Session,
    document_id: str,
    owner_id: str = "default",
):
    """Look up document metadata and verify its stored PDF exists on disk."""
    document = get_document_with_pages(db, document_id, owner_id=owner_id)
    file_path = resolve_stored_document_path(document.file_path)
    return document, file_path


def delete_document_by_id(
    db: Session,
    document_id: str,
    owner_id: str = "default",
) -> tuple[str, int]:
    """Delete a document record, its persisted PDF file, and its FAISS vectors."""
    stmt = select(Document).where(
        Document.id == document_id,
        Document.owner_id == owner_id,
    )
    document = db.execute(stmt).scalar_one_or_none()
    if document is None:
        raise AppException(
            message=f"Document '{document_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="document_not_found",
        )

    chunk_ids = [
        int(row[0])
        for row in db.execute(
            select(DocumentChunk.id).where(
                DocumentChunk.document_id == document_id,
                DocumentChunk.owner_id == owner_id,
            )
        ).all()
    ]
    relative_file_path = document.file_path

    try:
        db.delete(document)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            message="Failed to delete document record from database.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc

    removed_vectors = 0
    if chunk_ids:
        removed_vectors = remove_vectors_from_index(owner_id, chunk_ids)

    try:
        stored_path = resolve_stored_document_path(relative_file_path)
        remove_file_if_exists(stored_path)
    except AppException:
        # DB row is already deleted; ignore missing disk file.
        pass

    return document_id, removed_vectors
