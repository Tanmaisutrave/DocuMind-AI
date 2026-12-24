"""Transitional MySQL compatibility helpers for M3-M6 document services.

During M3, MongoDB (`documents` and `document_pages`) is authoritative for document
metadata and extracted pages. Unnecessary dual writes to MySQL are avoided on M3
upload, list, detail, stream, and delete endpoints.

Because `document_chunks` (M4), `document_summaries`/`document_insights`/
`suggested_questions` (M6), and `rag_service` (M5) still read MySQL and declare
`FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE`, this module:
1. Materializes a MySQL `Document` + `DocumentPage` stub ONLY when a legacy M4/M6
   MySQL operation runs on a MongoDB-created document.
2. Synchronizes post-indexing status fields (`embedding_status`, `embedding_model`,
   `chunk_count`, `error_message`) back to authoritative MongoDB `documents`.
3. Collects MySQL chunk IDs for FAISS cleanup and removes any transitional MySQL
   document/child rows when deleting a MongoDB document.
"""

from datetime import datetime, timezone
from typing import Any

from fastapi import status
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.exceptions import AppException
from app.database.indexes import DOCUMENT_PAGES_COLLECTION, DOCUMENTS_COLLECTION
from app.models.document import Document, DocumentChunk, DocumentPage
from app.services.storage_service import remove_file_if_exists, resolve_stored_document_path
from app.services.vector_service import remove_vectors_from_index


def _sync_stub_to_mysql(
    mysql_db: Session,
    doc_data: dict[str, Any],
    pages_data: list[dict[str, Any]],
) -> None:
    document_id = str(doc_data["_id"])
    owner_id = str(doc_data["owner_id"])

    existing = mysql_db.execute(
        select(Document).where(Document.id == document_id)
    ).scalar_one_or_none()
    if existing is not None:
        if existing.owner_id != owner_id:
            raise AppException(
                message="Document ownership mismatch between MongoDB and MySQL compatibility store.",
                status_code=status.HTTP_409_CONFLICT,
                code="mysql_document_conflict",
            )
        return

    try:
        mysql_doc = Document(
            id=document_id,
            owner_id=owner_id,
            original_filename=str(doc_data["original_filename"]),
            stored_filename=str(doc_data["stored_filename"]),
            file_path=str(doc_data["file_path"]),
            mime_type=str(doc_data.get("mime_type") or "application/pdf"),
            file_size=int(doc_data["file_size"]),
            page_count=int(doc_data.get("page_count", 0)),
            extracted_char_count=int(doc_data.get("extracted_char_count", 0)),
            processing_status=str(doc_data.get("processing_status") or "processed"),
            embedding_status=str(doc_data.get("embedding_status") or "pending"),
            embedding_model=doc_data.get("embedding_model"),
            chunk_count=int(doc_data.get("chunk_count", 0)),
            error_message=doc_data.get("error_message"),
            pdf_title=doc_data.get("pdf_title"),
            pdf_author=doc_data.get("pdf_author"),
            created_at=doc_data.get("created_at") or datetime.now(timezone.utc),
            updated_at=doc_data.get("updated_at") or datetime.now(timezone.utc),
            pages=[
                DocumentPage(
                    page_number=int(p["page_number"]),
                    content=str(p.get("content") or ""),
                    char_count=int(p.get("char_count", 0)),
                )
                for p in pages_data
            ],
        )
        mysql_db.add(mysql_doc)
        mysql_db.commit()
    except SQLAlchemyError as exc:
        mysql_db.rollback()
        raise AppException(
            message="Failed to prepare MySQL compatibility metadata for legacy operation.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc


def _mysql_has_document(mysql_db: Session, document_id: str) -> bool:
    return (
        mysql_db.execute(
            select(Document.id).where(Document.id == document_id)
        ).scalar_one_or_none()
        is not None
    )


async def ensure_mysql_documents_for_legacy_services(
    mongo_db: AsyncDatabase | None,
    mysql_db: Session,
    document_ids: list[str],
    owner_id: str,
) -> None:
    """Materialize transitional MySQL stub rows only when needed by M4-M6 services."""
    if mongo_db is None or not document_ids:
        return

    for doc_id in document_ids:
        has_row = await run_in_threadpool(_mysql_has_document, mysql_db, doc_id)
        if has_row:
            continue

        try:
            doc_data = await mongo_db[DOCUMENTS_COLLECTION].find_one(
                {"_id": doc_id, "owner_id": owner_id}
            )
            if doc_data is None:
                continue
            pages_cursor = (
                mongo_db[DOCUMENT_PAGES_COLLECTION]
                .find({"document_id": doc_id, "owner_id": owner_id})
                .sort("page_number", 1)
            )
            pages_data = await pages_cursor.to_list(length=5000)
        except PyMongoError as exc:
            raise AppException(
                message="Database service is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="database_unavailable",
            ) from exc

        await run_in_threadpool(_sync_stub_to_mysql, mysql_db, doc_data, pages_data)


def _read_mysql_indexing_fields(
    mysql_db: Session,
    document_id: str,
    owner_id: str,
) -> dict[str, Any] | None:
    doc = mysql_db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.owner_id == owner_id,
        )
    ).scalar_one_or_none()
    if doc is None:
        return None
    return {
        "embedding_status": doc.embedding_status,
        "embedding_model": doc.embedding_model,
        "chunk_count": doc.chunk_count,
        "error_message": doc.error_message,
        "updated_at": datetime.now(timezone.utc),
    }


async def sync_mongo_document_indexing_status(
    mongo_db: AsyncDatabase,
    mysql_db: Session,
    document_id: str,
    owner_id: str,
) -> None:
    """Copy M4 indexing results from transitional MySQL back to authoritative MongoDB."""
    fields = await run_in_threadpool(
        _read_mysql_indexing_fields,
        mysql_db,
        document_id,
        owner_id,
    )
    if fields is None:
        return
    try:
        await mongo_db[DOCUMENTS_COLLECTION].update_one(
            {"_id": document_id, "owner_id": owner_id},
            {"$set": fields},
        )
    except PyMongoError as exc:
        raise AppException(
            message="Failed to update document indexing metadata in MongoDB.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc


def cleanup_mysql_document_artifacts(
    mysql_db: Session,
    document_id: str,
    owner_id: str,
) -> list[int]:
    """Return MySQL chunk IDs for FAISS cleanup and delete transitional MySQL rows."""
    try:
        chunk_ids = [
            int(row[0])
            for row in mysql_db.execute(
                select(DocumentChunk.id).where(
                    DocumentChunk.document_id == document_id,
                    DocumentChunk.owner_id == owner_id,
                )
            ).all()
        ]
        mysql_doc = mysql_db.execute(
            select(Document).where(
                Document.id == document_id,
                Document.owner_id == owner_id,
            )
        ).scalar_one_or_none()
        if mysql_doc is not None:
            mysql_db.delete(mysql_doc)
            mysql_db.commit()
        return chunk_ids
    except SQLAlchemyError as exc:
        mysql_db.rollback()
        raise AppException(
            message="Failed to clean up transitional MySQL document records.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc


def delete_mysql_document_by_id(
    db: Session,
    document_id: str,
    owner_id: str = "default",
) -> tuple[str, int]:
    """Legacy synchronous delete helper retained for M4/M6 direct unit tests until M4/M6."""
    document = db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.owner_id == owner_id,
        )
    ).scalar_one_or_none()
    if document is None:
        raise AppException(
            message=f"Document '{document_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="document_not_found",
        )

    relative_file_path = document.file_path
    chunk_ids = cleanup_mysql_document_artifacts(db, document_id, owner_id)

    removed_vectors = 0
    if chunk_ids:
        removed_vectors = remove_vectors_from_index(owner_id, chunk_ids)

    try:
        stored_path = resolve_stored_document_path(relative_file_path)
        remove_file_if_exists(stored_path)
    except AppException:
        pass

    return document_id, removed_vectors
