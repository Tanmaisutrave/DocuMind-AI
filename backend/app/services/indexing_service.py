"""Asynchronous document indexing and semantic retrieval orchestration (MongoDB + Gemini + FAISS)."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import time
from typing import Any
from weakref import WeakKeyDictionary

from fastapi import status
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError
from starlette.concurrency import run_in_threadpool

from app.core.diagnostics import get_request_id
from app.core.exceptions import AppException
from app.database.indexes import (
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from app.services.chunk_service import (
    create_chunks,
    delete_chunks_by_document,
    delete_chunks_by_ids,
    find_reusable_chunks_by_hashes,
    get_allowed_faiss_ids_for_documents,
    get_chunks_by_faiss_ids,
    list_raw_chunks_by_document,
)
from app.services.chunking_service import ChunkInputPage, split_pages_into_chunks
from app.services.counter_service import allocate_faiss_ids
from app.services.embedding_service import EmbeddingService
from app.services.vector_service import (
    reconstruct_vectors_by_ids,
    remove_vectors_from_index,
    replace_vectors_in_index,
    search_owner_index,
)

logger = logging.getLogger(__name__)

_LOOP_DOC_LOCKS: WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = (
    WeakKeyDictionary()
)


async def _get_doc_index_lock(document_id: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    per_loop = _LOOP_DOC_LOCKS.get(loop)
    if per_loop is None:
        per_loop = {}
        _LOOP_DOC_LOCKS[loop] = per_loop
    lock = per_loop.get(document_id)
    if lock is None:
        lock = asyncio.Lock()
        per_loop[document_id] = lock
    return lock


@dataclass(frozen=True)
class IndexingResult:
    """Summary returned after indexing a document into MongoDB and FAISS."""

    document_id: str
    embedding_status: str
    embedding_model: str
    chunk_count: int
    skipped_repeated_embedding: bool


@dataclass(frozen=True)
class SearchResultItem:
    """Hydrated semantic search match with document and page provenance."""

    chunk_id: int
    chunk_uid: str
    document_id: str
    original_filename: str
    page_number: int
    chunk_index: int
    score: float
    content: str


async def _lookup_reusable_vectors(
    mongo_db: AsyncDatabase,
    owner_id: str,
    embedding_model: str,
    content_hashes: set[str],
    exclude_document_id: str,
) -> dict[str, list[float]]:
    """Reuse vectors already in the owner's FAISS index for identical chunk hashes."""
    id_to_hash = await find_reusable_chunks_by_hashes(
        mongo_db=mongo_db,
        owner_id=owner_id,
        embedding_model=embedding_model,
        content_hashes=content_hashes,
        exclude_document_id=exclude_document_id,
    )
    if not id_to_hash:
        return {}

    reconstructed = await run_in_threadpool(
        reconstruct_vectors_by_ids,
        owner_id,
        list(id_to_hash.keys()),
    )
    reusable: dict[str, list[float]] = {}
    for cid, vector in reconstructed.items():
        digest = id_to_hash.get(cid)
        if digest:
            reusable[digest] = vector
    return reusable


async def _record_indexing_failure(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
    error_message: str,
) -> None:
    try:
        await mongo_db[DOCUMENTS_COLLECTION].update_one(
            {"_id": document_id, "owner_id": owner_id},
            {
                "$set": {
                    "embedding_status": "failed",
                    "error_message": error_message[:1000],
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
    except PyMongoError:
        pass


async def _restore_old_chunks(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
    old_chunk_docs: list[dict[str, Any]],
) -> bool:
    """Attempt compensating restoration of previous chunks if re-indexing fails mid-flight."""
    try:
        await mongo_db[DOCUMENT_CHUNKS_COLLECTION].delete_many(
            {"document_id": document_id, "owner_id": owner_id}
        )
        if old_chunk_docs:
            await mongo_db[DOCUMENT_CHUNKS_COLLECTION].insert_many(
                old_chunk_docs,
                ordered=True,
            )
        return True
    except PyMongoError as exc:
        logger.error(
            "reconciliation_required operation=restore_chunks document_id=%s error=%s",
            document_id,
            type(exc).__name__,
        )
        return False


async def index_document(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
    force_reindex: bool = False,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    embedding_service: EmbeddingService | None = None,
) -> IndexingResult:
    """Chunk MongoDB pages, embed via Gemini, allocate FAISS IDs, and persist safely."""
    doc_lock = await _get_doc_index_lock(document_id)
    async with doc_lock:
        try:
            document = await mongo_db[DOCUMENTS_COLLECTION].find_one(
                {"_id": document_id, "owner_id": owner_id}
            )
            if document is None:
                raise AppException(
                    message=f"Document '{document_id}' was not found for this owner.",
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="document_not_found",
                )

            pages_cursor = (
                mongo_db[DOCUMENT_PAGES_COLLECTION]
                .find({"document_id": document_id, "owner_id": owner_id})
                .sort("page_number", 1)
            )
            page_docs = await pages_cursor.to_list(
                length=max(100, int(document.get("page_count", 0)) + 50)
            )
        except AppException:
            raise
        except PyMongoError as exc:
            raise AppException(
                message="Database service is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="database_unavailable",
            ) from exc

        if not page_docs:
            raise AppException(
                message="Document has no extracted pages available to index.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="no_extracted_pages",
            )

        embedder = embedding_service or EmbeddingService()
        active_model = embedder.model_name

        chunk_inputs = [
            ChunkInputPage(
                page_number=int(page["page_number"]),
                content=str(page.get("content") or ""),
            )
            for page in page_docs
        ]
        planned_chunks = await run_in_threadpool(
            split_pages_into_chunks,
            document_id=document_id,
            owner_id=owner_id,
            pages=chunk_inputs,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

        old_chunk_docs = await list_raw_chunks_by_document(mongo_db, document_id, owner_id)
        old_faiss_ids = [int(c["faiss_id"]) for c in old_chunk_docs if "faiss_id" in c]

        # Skip repeated embedding API calls when document is already indexed with same model & hashes
        if (
            not force_reindex
            and document.get("embedding_status") == "indexed"
            and document.get("embedding_model") == active_model
            and len(old_chunk_docs) == len(planned_chunks)
        ):
            existing_hashes = [str(c["content_hash"]) for c in old_chunk_docs]
            planned_hashes = [c.content_hash for c in planned_chunks]
            if existing_hashes == planned_hashes:
                return IndexingResult(
                    document_id=document_id,
                    embedding_status="indexed",
                    embedding_model=active_model,
                    chunk_count=len(old_chunk_docs),
                    skipped_repeated_embedding=True,
                )

        reusable_cache = await _lookup_reusable_vectors(
            mongo_db=mongo_db,
            owner_id=owner_id,
            embedding_model=active_model,
            content_hashes={c.content_hash for c in planned_chunks},
            exclude_document_id=document_id,
        )

        # Step 1: Generate embeddings before mutating counters, MongoDB chunks, or FAISS
        try:
            vectors = await run_in_threadpool(
                embedder.embed_texts,
                [c.content for c in planned_chunks],
                cached_vectors_by_hash=reusable_cache,
            )
        except AppException as exc:
            await _record_indexing_failure(mongo_db, document_id, owner_id, exc.message)
            raise

        # Step 2: Atomically allocate strictly new int64 FAISS IDs (never reused if downstream fails)
        new_faiss_ids = await allocate_faiss_ids(
            mongo_db=mongo_db,
            count=len(planned_chunks),
        )

        now = datetime.now(timezone.utc)
        new_chunk_docs: list[dict[str, Any]] = [
            {
                "_id": chunk.chunk_uid,
                "chunk_uid": chunk.chunk_uid,
                "document_id": document_id,
                "owner_id": owner_id,
                "faiss_id": faiss_id,
                "page_number": chunk.page_number,
                "chunk_index": chunk.chunk_index,
                "content": chunk.content,
                "content_hash": chunk.content_hash,
                "char_count": chunk.char_count,
                "embedding_model": active_model,
                "created_at": now,
                "updated_at": now,
            }
            for chunk, faiss_id in zip(planned_chunks, new_faiss_ids)
        ]
        new_chunk_ids = [str(c["_id"]) for c in new_chunk_docs]

        # Step 3: Replace chunks in MongoDB (compensatingly restoring old chunks if insert fails)
        try:
            if old_chunk_docs:
                await delete_chunks_by_document(mongo_db, document_id, owner_id)
            await create_chunks(mongo_db, new_chunk_docs)
        except AppException as exc:
            if old_chunk_docs:
                await _restore_old_chunks(mongo_db, document_id, owner_id, old_chunk_docs)
            else:
                await _record_indexing_failure(mongo_db, document_id, owner_id, exc.message)
            raise

        # Step 4: Atomically update FAISS index (rolls back MongoDB chunks if FAISS write fails)
        try:
            await run_in_threadpool(
                replace_vectors_in_index,
                owner_id=owner_id,
                embedding_model=active_model,
                remove_chunk_ids=old_faiss_ids,
                add_chunk_ids=new_faiss_ids,
                add_embeddings=vectors,
            )
        except AppException as exc:
            restored = await _restore_old_chunks(mongo_db, document_id, owner_id, old_chunk_docs)
            if not restored or not old_chunk_docs:
                await _record_indexing_failure(mongo_db, document_id, owner_id, exc.message)
            raise

        # Step 5: Mark document indexing status in MongoDB (compensate FAISS + chunks on DB failure)
        try:
            await mongo_db[DOCUMENTS_COLLECTION].update_one(
                {"_id": document_id, "owner_id": owner_id},
                {
                    "$set": {
                        "embedding_status": "indexed",
                        "embedding_model": active_model,
                        "chunk_count": len(new_chunk_docs),
                        "error_message": None,
                        "updated_at": datetime.now(timezone.utc),
                    }
                },
            )
        except PyMongoError as exc:
            try:
                await run_in_threadpool(remove_vectors_from_index, owner_id, new_faiss_ids)
                await delete_chunks_by_ids(mongo_db, new_chunk_ids, owner_id)
                if old_chunk_docs:
                    await _restore_old_chunks(mongo_db, document_id, owner_id, old_chunk_docs)
            except Exception as comp_exc:
                logger.error(
                    "reconciliation_required operation=index_document_status document_id=%s error=%s",
                    document_id,
                    type(comp_exc).__name__,
                )
            raise AppException(
                message="Database service is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="database_unavailable",
            ) from exc

        return IndexingResult(
            document_id=document_id,
            embedding_status="indexed",
            embedding_model=active_model,
            chunk_count=len(new_chunk_docs),
            skipped_repeated_embedding=False,
        )


async def semantic_search_documents(
    mongo_db: AsyncDatabase,
    query: str,
    owner_id: str,
    document_ids: list[str] | None = None,
    top_k: int = 5,
    embedding_service: EmbeddingService | None = None,
    deadline_at: float | None = None,
) -> tuple[str, list[SearchResultItem]]:
    """Search an owner's FAISS index and hydrate matching MongoDB document chunks."""
    embedder = embedding_service or EmbeddingService()
    active_model = embedder.model_name
    req_id = get_request_id()

    allowed_chunk_ids: set[int] | None = None
    if document_ids is not None:
        if len(document_ids) == 0:
            return active_model, []
        allowed_chunk_ids = await get_allowed_faiss_ids_for_documents(
            mongo_db=mongo_db,
            owner_id=owner_id,
            document_ids=document_ids,
        )
        if not allowed_chunk_ids:
            return active_model, []

    embed_started = time.monotonic()
    if deadline_at is not None:
        query_vector = await run_in_threadpool(
            embedder.embed_query,
            query,
            deadline_at=deadline_at,
        )
    else:
        query_vector = await run_in_threadpool(embedder.embed_query, query)
    embed_ms = (time.monotonic() - embed_started) * 1000.0

    faiss_started = time.monotonic()
    try:
        hits = await run_in_threadpool(
            search_owner_index,
            owner_id=owner_id,
            query_embedding=query_vector,
            top_k=top_k,
            allowed_chunk_ids=allowed_chunk_ids,
            expected_embedding_model=active_model,
        )
    except AppException as exc:
        faiss_ms = (time.monotonic() - faiss_started) * 1000.0
        logger.warning(
            "rag_stage_failed request_id=%s stage=faiss_retrieval operation=search_owner_index "
            "model=%s app_code=%s http_status=%s duration_ms=%.1f",
            req_id,
            active_model,
            exc.code,
            exc.status_code,
            faiss_ms,
        )
        raise
    faiss_ms = (time.monotonic() - faiss_started) * 1000.0

    if not hits:
        logger.info(
            "rag_retrieval_completed request_id=%s stage=faiss_retrieval model=%s "
            "embed_ms=%.1f faiss_ms=%.1f hits=0",
            req_id,
            active_model,
            embed_ms,
            faiss_ms,
        )
        return active_model, []

    hit_ids = [h.chunk_id for h in hits]
    chunks_by_faiss = await get_chunks_by_faiss_ids(
        mongo_db=mongo_db,
        faiss_ids=hit_ids,
        owner_id=owner_id,
    )
    if not chunks_by_faiss:
        return active_model, []

    referenced_doc_ids = list({chunk.document_id for chunk in chunks_by_faiss.values()})
    mongo_started = time.monotonic()
    try:
        doc_cursor = mongo_db[DOCUMENTS_COLLECTION].find(
            {"_id": {"$in": referenced_doc_ids}, "owner_id": owner_id},
            {"original_filename": 1},
        )
        doc_rows = await doc_cursor.to_list(length=len(referenced_doc_ids))
    except PyMongoError as exc:
        mongo_ms = (time.monotonic() - mongo_started) * 1000.0
        logger.warning(
            "rag_stage_failed request_id=%s stage=mongodb_retrieval operation=hydrate_documents "
            "app_code=database_unavailable http_status=503 exception_class=%s duration_ms=%.1f",
            req_id,
            type(exc).__name__,
            mongo_ms,
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    logger.info(
        "rag_retrieval_completed request_id=%s stage=faiss_retrieval model=%s "
        "embed_ms=%.1f faiss_ms=%.1f hits=%d",
        req_id,
        active_model,
        embed_ms,
        faiss_ms,
        len(hits),
    )

    filenames_by_doc_id = {
        str(row["_id"]): str(row["original_filename"]) for row in doc_rows
    }

    results: list[SearchResultItem] = []
    for hit in hits:
        chunk = chunks_by_faiss.get(hit.chunk_id)
        if chunk is None:
            continue
        filename = filenames_by_doc_id.get(chunk.document_id)
        if filename is None:
            continue
        results.append(
            SearchResultItem(
                chunk_id=chunk.faiss_id,
                chunk_uid=chunk.chunk_uid,
                document_id=chunk.document_id,
                original_filename=filename,
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                score=hit.score,
                content=chunk.content,
            )
        )

    return active_model, results
