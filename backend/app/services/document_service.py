"""Business logic for uploading, extracting, listing, streaming, and deleting PDFs in MongoDB."""

from datetime import datetime, timezone
import logging
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from fastapi import UploadFile, status
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.exceptions import AppException
from app.database.indexes import (
    DOCUMENT_INSIGHTS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENT_SUMMARIES_COLLECTION,
    DOCUMENTS_COLLECTION,
    SUGGESTED_QUESTIONS_COLLECTION,
)
from app.schemas.document import DocumentPageRecord, DocumentRecord
from app.services.chunk_service import delete_chunks_by_document, list_raw_chunks_by_document
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document
from app.services.mysql_document_compat import cleanup_mysql_document_artifacts
from app.services.pdf_service import extract_pdf_content
from app.services.storage_service import (
    remove_file_if_exists,
    resolve_stored_document_path,
    save_upload_file_safely,
)
from app.services.vector_service import remove_vectors_from_index
from app.utils.file_security import validate_pdf_upload_metadata

logger = logging.getLogger(__name__)


def to_document_record(doc: dict[str, Any]) -> DocumentRecord:
    """Map an authoritative MongoDB `documents` entry into DocumentRecord."""
    return DocumentRecord(
        id=str(doc["_id"]),
        owner_id=str(doc["owner_id"]),
        original_filename=str(doc["original_filename"]),
        stored_filename=str(doc["stored_filename"]),
        file_path=str(doc["file_path"]),
        mime_type=str(doc["mime_type"]),
        file_size=int(doc["file_size"]),
        page_count=int(doc.get("page_count", 0)),
        extracted_char_count=int(doc.get("extracted_char_count", 0)),
        processing_status=str(doc.get("processing_status") or "processed"),
        embedding_status=str(doc.get("embedding_status") or "pending"),
        embedding_model=doc.get("embedding_model"),
        chunk_count=int(doc.get("chunk_count", 0)),
        error_message=doc.get("error_message"),
        pdf_title=doc.get("pdf_title"),
        pdf_author=doc.get("pdf_author"),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


def to_page_record(page: dict[str, Any]) -> DocumentPageRecord:
    """Map an authoritative MongoDB `document_pages` entry into DocumentPageRecord."""
    return DocumentPageRecord(
        id=str(page["_id"]),
        document_id=str(page["document_id"]),
        owner_id=str(page["owner_id"]),
        page_number=int(page["page_number"]),
        content=str(page.get("content") or ""),
        char_count=int(page.get("char_count", 0)),
    )


async def _cleanup_failed_upload(
    mongo_db: AsyncDatabase,
    document_id: str,
    file_path: Path,
    remove_mongo: bool,
) -> None:
    """Compensate partial MongoDB / disk writes after an upload persistence error."""
    if remove_mongo:
        try:
            await mongo_db[DOCUMENT_PAGES_COLLECTION].delete_many({"document_id": document_id})
            await mongo_db[DOCUMENTS_COLLECTION].delete_one({"_id": document_id})
        except Exception as comp_exc:
            logger.error(
                "reconciliation_required operation=upload_document document_id=%s cleanup_error=%s",
                document_id,
                type(comp_exc).__name__,
            )
    await run_in_threadpool(remove_file_if_exists, file_path)


async def upload_and_process_document(
    mongo_db: AsyncDatabase,
    upload_file: UploadFile,
    owner_id: str,
    auto_index: bool = True,
    embedding_service: EmbeddingService | None = None,
    mysql_db: Session | None = None,
    document_id_override: str | None = None,
) -> DocumentRecord:
    """Validate, store, extract PDF pages in threadpool, and persist to MongoDB."""
    safe_original_name = validate_pdf_upload_metadata(
        filename=upload_file.filename,
        content_type=upload_file.content_type,
    )
    document_id = document_id_override or str(uuid4())
    stored_info = await save_upload_file_safely(upload_file, document_id)

    try:
        extracted = await run_in_threadpool(extract_pdf_content, stored_info.absolute_path)
    except AppException:
        await run_in_threadpool(remove_file_if_exists, stored_info.absolute_path)
        raise
    except Exception as exc:
        await run_in_threadpool(remove_file_if_exists, stored_info.absolute_path)
        raise AppException(
            message="An unexpected error occurred while processing the PDF.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="pdf_processing_error",
        ) from exc

    now = datetime.now(timezone.utc)
    document_doc: dict[str, Any] = {
        "_id": document_id,
        "owner_id": owner_id,
        "original_filename": safe_original_name,
        "stored_filename": stored_info.stored_filename,
        "file_path": stored_info.relative_path,
        "mime_type": "application/pdf",
        "file_size": stored_info.file_size,
        "page_count": extracted.page_count,
        "extracted_char_count": extracted.extracted_char_count,
        "processing_status": "processed",
        "embedding_status": "pending",
        "embedding_model": None,
        "chunk_count": 0,
        "error_message": None,
        "pdf_title": extracted.pdf_title,
        "pdf_author": extracted.pdf_author,
        "created_at": now,
        "updated_at": now,
    }
    page_docs: list[dict[str, Any]] = [
        {
            "_id": str(uuid4()),
            "document_id": document_id,
            "owner_id": owner_id,
            "page_number": page.page_number,
            "content": page.content,
            "char_count": page.char_count,
        }
        for page in extracted.pages
    ]

    try:
        await mongo_db[DOCUMENTS_COLLECTION].insert_one(document_doc)
    except DuplicateKeyError as exc:
        await run_in_threadpool(remove_file_if_exists, stored_info.absolute_path)
        raise AppException(
            message="A document with this identifier already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="duplicate_document",
        ) from exc
    except PyMongoError as exc:
        await run_in_threadpool(remove_file_if_exists, stored_info.absolute_path)
        logger.warning(
            "Document metadata persistence failed (document_id=%s, error=%s).",
            document_id,
            type(exc).__name__,
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    try:
        if page_docs:
            await mongo_db[DOCUMENT_PAGES_COLLECTION].insert_many(page_docs, ordered=True)
    except DuplicateKeyError as exc:
        await _cleanup_failed_upload(
            mongo_db,
            document_id,
            stored_info.absolute_path,
            remove_mongo=True,
        )
        raise AppException(
            message="Conflicting page metadata detected for this document.",
            status_code=status.HTTP_409_CONFLICT,
            code="duplicate_document_page",
        ) from exc
    except PyMongoError as exc:
        await _cleanup_failed_upload(
            mongo_db,
            document_id,
            stored_info.absolute_path,
            remove_mongo=True,
        )
        logger.warning(
            "Document pages persistence failed; rolled back metadata and file "
            "(document_id=%s, error=%s).",
            document_id,
            type(exc).__name__,
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    # Auto-index directly against MongoDB + FAISS (no MySQL dependency or dual write)
    if auto_index and (embedding_service is not None or settings.is_gemini_configured):
        try:
            await index_document(
                mongo_db=mongo_db,
                document_id=document_id,
                owner_id=owner_id,
                embedding_service=embedding_service,
            )
        except AppException:
            # Keep extracted MongoDB document persisted with failed status so user can retry.
            pass
        refreshed = await mongo_db[DOCUMENTS_COLLECTION].find_one(
            {"_id": document_id, "owner_id": owner_id}
        )
        if refreshed is not None:
            document_doc = refreshed

    return to_document_record(document_doc)


async def list_documents(
    mongo_db: AsyncDatabase,
    owner_id: str,
    search: str | None = None,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[DocumentRecord], int]:
    """Return paginated documents owned by `owner_id` ordered by newest upload."""
    query_filter: dict[str, Any] = {"owner_id": owner_id}
    if search and search.strip():
        query_filter["original_filename"] = {
            "$regex": re.escape(search.strip()),
            "$options": "i",
        }
    if status_filter and status_filter.strip():
        query_filter["processing_status"] = status_filter.strip()

    try:
        total = int(await mongo_db[DOCUMENTS_COLLECTION].count_documents(query_filter))
        cursor = (
            mongo_db[DOCUMENTS_COLLECTION]
            .find(query_filter)
            .sort("created_at", -1)
            .skip(offset)
            .limit(limit)
        )
        docs = await cursor.to_list(length=limit)
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    return [to_document_record(d) for d in docs], total


async def get_document_with_pages(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
) -> tuple[DocumentRecord, list[DocumentPageRecord]]:
    """Fetch an owned document and all 1-indexed extracted pages from MongoDB."""
    try:
        doc = await mongo_db[DOCUMENTS_COLLECTION].find_one(
            {"_id": document_id, "owner_id": owner_id}
        )
        if doc is None:
            raise AppException(
                message=f"Document '{document_id}' was not found.",
                status_code=status.HTTP_404_NOT_FOUND,
                code="document_not_found",
            )

        page_cursor = (
            mongo_db[DOCUMENT_PAGES_COLLECTION]
            .find({"document_id": document_id, "owner_id": owner_id})
            .sort("page_number", 1)
        )
        page_docs = await page_cursor.to_list(length=max(100, int(doc.get("page_count", 0)) + 50))
    except AppException:
        raise
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    return to_document_record(doc), [to_page_record(p) for p in page_docs]


async def get_document_file_path(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
) -> tuple[DocumentRecord, Path]:
    """Look up document metadata in MongoDB and verify its stored PDF exists on disk."""
    try:
        doc = await mongo_db[DOCUMENTS_COLLECTION].find_one(
            {"_id": document_id, "owner_id": owner_id}
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if doc is None:
        raise AppException(
            message=f"Document '{document_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="document_not_found",
        )

    record = to_document_record(doc)
    file_path = await run_in_threadpool(resolve_stored_document_path, record.file_path)
    return record, file_path


async def delete_document_by_id(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
    mysql_db: Session | None = None,
) -> tuple[str, int]:
    """Delete MongoDB document metadata/pages, legacy MySQL artifacts, FAISS vectors, and PDF file."""
    try:
        doc = await mongo_db[DOCUMENTS_COLLECTION].find_one(
            {"_id": document_id, "owner_id": owner_id}
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if doc is None:
        raise AppException(
            message=f"Document '{document_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="document_not_found",
        )

    relative_file_path = str(doc["file_path"])
    stored_filename = str(doc["stored_filename"])

    # Collect authoritative MongoDB chunk FAISS IDs before removing records
    raw_chunks = await list_raw_chunks_by_document(mongo_db, document_id, owner_id)
    mongo_faiss_ids = [int(c["faiss_id"]) for c in raw_chunks if "faiss_id" in c]

    # Delete MongoDB chunks, intelligence artifacts, pages, and document metadata
    try:
        await delete_chunks_by_document(mongo_db, document_id, owner_id)
        await mongo_db[DOCUMENT_SUMMARIES_COLLECTION].delete_many(
            {"document_id": document_id, "owner_id": owner_id}
        )
        await mongo_db[DOCUMENT_INSIGHTS_COLLECTION].delete_many(
            {"document_id": document_id, "owner_id": owner_id}
        )
        await mongo_db[SUGGESTED_QUESTIONS_COLLECTION].delete_many(
            {"document_id": document_id, "owner_id": owner_id}
        )
        await mongo_db[DOCUMENT_PAGES_COLLECTION].delete_many(
            {"document_id": document_id, "owner_id": owner_id}
        )
        del_result = await mongo_db[DOCUMENTS_COLLECTION].delete_one(
            {"_id": document_id, "owner_id": owner_id}
        )
        if del_result.deleted_count == 0:
            raise AppException(
                message=f"Document '{document_id}' was not found.",
                status_code=status.HTTP_404_NOT_FOUND,
                code="document_not_found",
            )
    except AppException:
        raise
    except PyMongoError as exc:
        logger.error(
            "reconciliation_required operation=delete_document document_id=%s error=%s",
            document_id,
            type(exc).__name__,
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    mysql_chunk_ids: list[int] = []
    if mysql_db is not None:
        try:
            mysql_chunk_ids = await run_in_threadpool(
                cleanup_mysql_document_artifacts,
                mysql_db,
                document_id,
                owner_id,
            )
        except AppException as exc:
            logger.error(
                "reconciliation_required operation=delete_document_mysql_cleanup document_id=%s error=%s",
                document_id,
                exc.code,
            )
            raise

    all_faiss_ids = list(dict.fromkeys(mongo_faiss_ids + mysql_chunk_ids))
    removed_vectors = 0
    if all_faiss_ids:
        try:
            removed_vectors = await run_in_threadpool(
                remove_vectors_from_index,
                owner_id,
                all_faiss_ids,
            )
        except AppException as exc:
            logger.error(
                "reconciliation_required operation=delete_document_faiss document_id=%s error=%s",
                document_id,
                exc.code,
            )
            raise

    # Guard against deleting a file referenced by another document record
    other_ref = None
    try:
        other_ref = await mongo_db[DOCUMENTS_COLLECTION].find_one(
            {"stored_filename": stored_filename},
            {"_id": 1},
        )
    except PyMongoError:
        other_ref = {"_id": "unknown"}

    if other_ref is None:
        try:
            stored_path = await run_in_threadpool(resolve_stored_document_path, relative_file_path)
            await run_in_threadpool(remove_file_if_exists, stored_path)
        except AppException:
            # Metadata is already removed; missing disk file does not block deletion completion.
            pass

    return document_id, removed_vectors
