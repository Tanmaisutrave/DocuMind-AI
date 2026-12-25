"""Transitional MySQL compatibility helpers for M3-M6 services.

During M3 and M4:
- MongoDB is authoritative for `documents`, `document_pages`, `document_chunks`,
  and `counters`.
- Unnecessary dual writes to MySQL are avoided on upload, listing, indexing,
  semantic search, and deletion endpoints.
- Because `rag_service` (M5), `chat_history_service` (M5), and `intelligence`
  services (M6) still run against MySQL until M5/M6 migrate, this module
  provides lazy on-demand MySQL stub bridging and preserves synchronous MySQL
  search helpers for untouched M5/M6 services and pre-M5/M6 tests.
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
from app.database.indexes import (
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from app.models.document import Document, DocumentChunk, DocumentPage
from app.services import indexing_service as _indexing_service
from app.services.chunking_service import ChunkInputPage, split_pages_into_chunks
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import IndexingResult, SearchResultItem
from app.services.storage_service import remove_file_if_exists, resolve_stored_document_path
from app.services.vector_service import (
    add_vectors_to_index,
    reconstruct_vectors_by_ids,
    remove_vectors_from_index,
    search_owner_index,
)


def _sync_stub_to_mysql(
    mysql_db: Session,
    doc_data: dict[str, Any],
    pages_data: list[dict[str, Any]],
    chunks_data: list[dict[str, Any]],
) -> None:
    document_id = str(doc_data["_id"])
    owner_id = str(doc_data["owner_id"])

    try:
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
            # Update indexing metadata on existing stub if newly indexed in MongoDB
            existing.embedding_status = str(doc_data.get("embedding_status") or existing.embedding_status)
            existing.embedding_model = doc_data.get("embedding_model")
            existing.chunk_count = int(doc_data.get("chunk_count", existing.chunk_count))
            existing.error_message = doc_data.get("error_message")
        else:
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
            mysql_db.flush()

        # Sync chunks if MongoDB has indexed chunks and MySQL does not yet have them
        if chunks_data:
            existing_chunk_ids = {
                int(row[0])
                for row in mysql_db.execute(
                    select(DocumentChunk.id).where(DocumentChunk.document_id == document_id)
                ).all()
            }
            mongo_chunk_ids = {int(c["faiss_id"]) for c in chunks_data}
            if existing_chunk_ids != mongo_chunk_ids:
                if existing_chunk_ids:
                    for stale in mysql_db.execute(
                        select(DocumentChunk).where(DocumentChunk.document_id == document_id)
                    ).scalars().all():
                        mysql_db.delete(stale)
                    mysql_db.flush()
                mysql_db.add_all(
                    [
                        DocumentChunk(
                            id=int(c["faiss_id"]),
                            chunk_uid=str(c.get("chunk_uid") or c["_id"]),
                            document_id=document_id,
                            owner_id=owner_id,
                            page_number=int(c["page_number"]),
                            chunk_index=int(c["chunk_index"]),
                            content=str(c["content"]),
                            content_hash=str(c["content_hash"]),
                            char_count=int(c.get("char_count", len(str(c["content"])))),
                            embedding_model=str(c["embedding_model"]),
                            created_at=c.get("created_at") or datetime.now(timezone.utc),
                        )
                        for c in chunks_data
                    ]
                )

        mysql_db.commit()
    except AppException:
        mysql_db.rollback()
        raise
    except SQLAlchemyError as exc:
        mysql_db.rollback()
        raise AppException(
            message="Failed to prepare MySQL compatibility metadata for legacy operation.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc


def _mysql_has_synced_doc(mysql_db: Session, document_id: str, expected_chunks: int) -> bool:
    doc = mysql_db.execute(
        select(Document).where(Document.id == document_id)
    ).scalar_one_or_none()
    if doc is None:
        return False
    if expected_chunks > 0 and doc.chunk_count != expected_chunks:
        return False
    return True


async def ensure_mysql_documents_for_legacy_services(
    mongo_db: AsyncDatabase | None,
    mysql_db: Session,
    document_ids: list[str] | None,
    owner_id: str,
    sync_all_indexed: bool = False,
) -> None:
    """Materialize transitional MySQL stub rows only when needed by M5-M6 legacy services."""
    if mongo_db is None:
        return

    target_ids = list(document_ids or [])
    if sync_all_indexed:
        try:
            cursor = mongo_db[DOCUMENTS_COLLECTION].find(
                {
                    "owner_id": owner_id,
                    "embedding_status": "indexed",
                    "chunk_count": {"$gt": 0},
                },
                {"_id": 1},
            )
            docs = await cursor.to_list(length=500)
            for d in docs:
                did = str(d["_id"])
                if did not in target_ids:
                    target_ids.append(did)
        except PyMongoError as exc:
            raise AppException(
                message="Database service is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="database_unavailable",
            ) from exc

    for doc_id in target_ids:
        try:
            doc_data = await mongo_db[DOCUMENTS_COLLECTION].find_one(
                {"_id": doc_id, "owner_id": owner_id}
            )
            if doc_data is None:
                continue
            expected_chunks = int(doc_data.get("chunk_count", 0))
            already_synced = await run_in_threadpool(
                _mysql_has_synced_doc,
                mysql_db,
                doc_id,
                expected_chunks,
            )
            if already_synced:
                continue

            pages_cursor = (
                mongo_db[DOCUMENT_PAGES_COLLECTION]
                .find({"document_id": doc_id, "owner_id": owner_id})
                .sort("page_number", 1)
            )
            pages_data = await pages_cursor.to_list(length=5000)

            chunks_cursor = (
                mongo_db[DOCUMENT_CHUNKS_COLLECTION]
                .find({"document_id": doc_id, "owner_id": owner_id})
                .sort("chunk_index", 1)
            )
            chunks_data = await chunks_cursor.to_list(length=50000)
        except PyMongoError as exc:
            raise AppException(
                message="Database service is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="database_unavailable",
            ) from exc

        await run_in_threadpool(_sync_stub_to_mysql, mysql_db, doc_data, pages_data, chunks_data)


def cleanup_mysql_document_artifacts(
    mysql_db: Session,
    document_id: str,
    owner_id: str,
) -> list[int]:
    """Return any MySQL chunk IDs for FAISS cleanup and delete transitional MySQL rows."""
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
    """Legacy synchronous delete helper retained for untouched M6 SQLite cascade tests."""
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


def _lookup_reusable_vectors_mysql(
    db: Session,
    owner_id: str,
    embedding_model: str,
    content_hashes: set[str],
    exclude_document_id: str,
) -> dict[str, list[float]]:
    if not content_hashes:
        return {}
    rows = db.execute(
        select(DocumentChunk.id, DocumentChunk.content_hash).where(
            DocumentChunk.owner_id == owner_id,
            DocumentChunk.embedding_model == embedding_model,
            DocumentChunk.document_id != exclude_document_id,
            DocumentChunk.content_hash.in_(content_hashes),
        )
    ).all()
    if not rows:
        return {}
    id_to_hash: dict[int, str] = {}
    for chunk_id, digest in rows:
        if digest not in id_to_hash.values():
            id_to_hash[int(chunk_id)] = str(digest)
    reconstructed = reconstruct_vectors_by_ids(owner_id, list(id_to_hash.keys()))
    return {
        id_to_hash[cid]: vector
        for cid, vector in reconstructed.items()
        if cid in id_to_hash
    }


def index_document_mysql(
    db: Session,
    document_id: str,
    owner_id: str = "default",
    force_reindex: bool = False,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    embedding_service: EmbeddingService | None = None,
) -> IndexingResult:
    """Legacy synchronous MySQL indexer retained solely for untouched M5-M6 test fixtures."""
    from sqlalchemy.orm import selectinload

    document = db.execute(
        select(Document)
        .options(selectinload(Document.pages), selectinload(Document.chunks))
        .where(Document.id == document_id, Document.owner_id == owner_id)
    ).scalar_one_or_none()
    if document is None:
        raise AppException(
            message=f"Document '{document_id}' was not found for this owner.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="document_not_found",
        )
    if not document.pages:
        raise AppException(
            message="Document has no extracted pages available to index.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="no_extracted_pages",
        )

    embedder = embedding_service or _indexing_service.EmbeddingService()
    active_model = embedder.model_name
    planned_chunks = split_pages_into_chunks(
        document_id=document.id,
        owner_id=document.owner_id,
        pages=[ChunkInputPage(page_number=p.page_number, content=p.content) for p in document.pages],
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    if (
        not force_reindex
        and document.embedding_status == "indexed"
        and document.embedding_model == active_model
        and len(document.chunks) == len(planned_chunks)
        and [c.content_hash for c in sorted(document.chunks, key=lambda x: x.chunk_index)]
        == [c.content_hash for c in planned_chunks]
    ):
        return IndexingResult(
            document_id=document.id,
            embedding_status="indexed",
            embedding_model=active_model,
            chunk_count=len(document.chunks),
            skipped_repeated_embedding=True,
        )

    old_chunk_ids = [chunk.id for chunk in document.chunks]
    reusable_cache = _lookup_reusable_vectors_mysql(
        db=db,
        owner_id=document.owner_id,
        embedding_model=active_model,
        content_hashes={c.content_hash for c in planned_chunks},
        exclude_document_id=document.id,
    )
    vectors = embedder.embed_texts([c.content for c in planned_chunks], cached_vectors_by_hash=reusable_cache)
    if old_chunk_ids:
        for existing_chunk in list(document.chunks):
            db.delete(existing_chunk)
        db.flush()

    new_chunk_rows = [
        DocumentChunk(
            chunk_uid=c.chunk_uid,
            document_id=document.id,
            owner_id=document.owner_id,
            page_number=c.page_number,
            chunk_index=c.chunk_index,
            content=c.content,
            content_hash=c.content_hash,
            char_count=c.char_count,
            embedding_model=active_model,
        )
        for c in planned_chunks
    ]
    db.add_all(new_chunk_rows)
    db.flush()
    new_chunk_ids = [row.id for row in new_chunk_rows]
    if old_chunk_ids:
        remove_vectors_from_index(document.owner_id, old_chunk_ids)
    add_vectors_to_index(document.owner_id, active_model, new_chunk_ids, vectors)
    document.embedding_status = "indexed"
    document.embedding_model = active_model
    document.chunk_count = len(new_chunk_rows)
    document.error_message = None
    db.commit()
    db.refresh(document)
    return IndexingResult(
        document_id=document.id,
        embedding_status="indexed",
        embedding_model=active_model,
        chunk_count=len(new_chunk_rows),
        skipped_repeated_embedding=False,
    )


def semantic_search_documents_mysql(
    db: Session,
    query: str,
    owner_id: str = "default",
    document_ids: list[str] | None = None,
    top_k: int = 5,
    embedding_service: EmbeddingService | None = None,
) -> tuple[str, list[SearchResultItem]]:
    """Legacy synchronous MySQL semantic search retained solely for untouched M5-M6 services."""
    embedder = embedding_service or _indexing_service.EmbeddingService()
    active_model = embedder.model_name
    allowed_chunk_ids: set[int] | None = None
    if document_ids is not None:
        if len(document_ids) == 0:
            return active_model, []
        allowed_chunk_ids = {
            int(row[0])
            for row in db.execute(
                select(DocumentChunk.id).where(
                    DocumentChunk.owner_id == owner_id,
                    DocumentChunk.document_id.in_(document_ids),
                )
            ).all()
        }
        if not allowed_chunk_ids:
            return active_model, []

    query_vector = embedder.embed_query(query)
    hits = search_owner_index(
        owner_id=owner_id,
        query_embedding=query_vector,
        top_k=top_k,
        allowed_chunk_ids=allowed_chunk_ids,
        expected_embedding_model=active_model,
    )
    if not hits:
        return active_model, []

    rows = db.execute(
        select(DocumentChunk, Document.original_filename)
        .join(Document, DocumentChunk.document_id == Document.id)
        .where(
            DocumentChunk.owner_id == owner_id,
            DocumentChunk.id.in_([h.chunk_id for h in hits]),
        )
    ).all()
    by_id = {int(c.id): (c, str(fn)) for c, fn in rows}
    results = []
    for hit in hits:
        entry = by_id.get(hit.chunk_id)
        if entry is None:
            continue
        c, fn = entry
        results.append(
            SearchResultItem(
                chunk_id=c.id,
                chunk_uid=c.chunk_uid,
                document_id=c.document_id,
                original_filename=fn,
                page_number=c.page_number,
                chunk_index=c.chunk_index,
                score=hit.score,
                content=c.content,
            )
        )
    return active_model, results
