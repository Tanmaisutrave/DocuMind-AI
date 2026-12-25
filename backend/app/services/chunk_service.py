"""Asynchronous MongoDB service for document chunk persistence and owner-isolated lookup."""

from typing import Any

from fastapi import status
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.core.exceptions import AppException
from app.database.indexes import DOCUMENT_CHUNKS_COLLECTION
from app.schemas.document import DocumentChunkRecord


def to_chunk_record(doc: dict[str, Any]) -> DocumentChunkRecord:
    """Map a raw MongoDB `document_chunks` document into DocumentChunkRecord."""
    chunk_id = str(doc["_id"])
    return DocumentChunkRecord(
        id=chunk_id,
        chunk_uid=str(doc.get("chunk_uid") or chunk_id),
        document_id=str(doc["document_id"]),
        owner_id=str(doc["owner_id"]),
        faiss_id=int(doc["faiss_id"]),
        page_number=int(doc["page_number"]),
        chunk_index=int(doc["chunk_index"]),
        content=str(doc["content"]),
        content_hash=str(doc["content_hash"]),
        char_count=int(doc.get("char_count", len(str(doc["content"])))),
        embedding_model=str(doc["embedding_model"]),
        created_at=doc["created_at"],
        updated_at=doc.get("updated_at") or doc["created_at"],
    )


async def create_chunks(
    mongo_db: AsyncDatabase,
    chunk_docs: list[dict[str, Any]],
) -> list[DocumentChunkRecord]:
    """Insert chunk records into MongoDB `document_chunks`, enforcing unique indexes."""
    if not chunk_docs:
        return []
    try:
        await mongo_db[DOCUMENT_CHUNKS_COLLECTION].insert_many(chunk_docs, ordered=True)
    except DuplicateKeyError as exc:
        raise AppException(
            message="Duplicate chunk index, chunk ID, or FAISS ID detected.",
            status_code=status.HTTP_409_CONFLICT,
            code="duplicate_chunk",
        ) from exc
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
    return [to_chunk_record(doc) for doc in chunk_docs]


async def get_chunk_by_id(
    mongo_db: AsyncDatabase,
    chunk_id: str,
    owner_id: str,
) -> DocumentChunkRecord | None:
    """Retrieve a single owner-scoped chunk by its MongoDB UUID string `_id`."""
    try:
        doc = await mongo_db[DOCUMENT_CHUNKS_COLLECTION].find_one(
            {"_id": chunk_id, "owner_id": owner_id}
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
    return to_chunk_record(doc) if doc is not None else None


async def get_chunk_by_faiss_id(
    mongo_db: AsyncDatabase,
    faiss_id: int,
    owner_id: str,
) -> DocumentChunkRecord | None:
    """Retrieve a single owner-scoped chunk by its int64 `faiss_id`."""
    try:
        doc = await mongo_db[DOCUMENT_CHUNKS_COLLECTION].find_one(
            {"faiss_id": int(faiss_id), "owner_id": owner_id}
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
    return to_chunk_record(doc) if doc is not None else None


async def get_chunks_by_faiss_ids(
    mongo_db: AsyncDatabase,
    faiss_ids: list[int],
    owner_id: str,
) -> dict[int, DocumentChunkRecord]:
    """Batch-load owner-scoped chunks indexed by their int64 `faiss_id`."""
    if not faiss_ids:
        return {}
    clean_ids = [int(fid) for fid in faiss_ids]
    try:
        cursor = mongo_db[DOCUMENT_CHUNKS_COLLECTION].find(
            {"owner_id": owner_id, "faiss_id": {"$in": clean_ids}}
        )
        docs = await cursor.to_list(length=len(clean_ids))
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
    return {int(doc["faiss_id"]): to_chunk_record(doc) for doc in docs}


async def list_chunks_by_document(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
) -> list[DocumentChunkRecord]:
    """List chunks for an owned document ordered by `chunk_index` ascending."""
    raw_docs = await list_raw_chunks_by_document(mongo_db, document_id, owner_id)
    return [to_chunk_record(doc) for doc in raw_docs]


async def list_raw_chunks_by_document(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
) -> list[dict[str, Any]]:
    """Return raw MongoDB chunk documents for `document_id` sorted by `chunk_index`."""
    try:
        cursor = (
            mongo_db[DOCUMENT_CHUNKS_COLLECTION]
            .find({"document_id": document_id, "owner_id": owner_id})
            .sort("chunk_index", 1)
        )
        return await cursor.to_list(length=50000)
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc


async def list_chunks_by_owner(
    mongo_db: AsyncDatabase,
    owner_id: str,
) -> list[DocumentChunkRecord]:
    """List all chunks belonging to `owner_id` ordered by document and chunk index."""
    try:
        cursor = (
            mongo_db[DOCUMENT_CHUNKS_COLLECTION]
            .find({"owner_id": owner_id})
            .sort([("document_id", 1), ("chunk_index", 1)])
        )
        docs = await cursor.to_list(length=100000)
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
    return [to_chunk_record(doc) for doc in docs]


async def count_chunks_by_document(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
) -> int:
    """Count chunks stored for an owned document."""
    try:
        return int(
            await mongo_db[DOCUMENT_CHUNKS_COLLECTION].count_documents(
                {"document_id": document_id, "owner_id": owner_id}
            )
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc


async def find_reusable_chunks_by_hashes(
    mongo_db: AsyncDatabase,
    owner_id: str,
    embedding_model: str,
    content_hashes: set[str],
    exclude_document_id: str,
) -> dict[int, str]:
    """Find `{faiss_id: content_hash}` from another document owned by the same user."""
    if not content_hashes:
        return {}
    try:
        cursor = mongo_db[DOCUMENT_CHUNKS_COLLECTION].find(
            {
                "owner_id": owner_id,
                "embedding_model": embedding_model,
                "document_id": {"$ne": exclude_document_id},
                "content_hash": {"$in": list(content_hashes)},
            },
            {"faiss_id": 1, "content_hash": 1},
        )
        docs = await cursor.to_list(length=max(100, len(content_hashes) * 4))
    except PyMongoError:
        return {}

    id_to_hash: dict[int, str] = {}
    seen_hashes: set[str] = set()
    for doc in docs:
        digest = str(doc.get("content_hash") or "")
        if digest and digest not in seen_hashes and "faiss_id" in doc:
            seen_hashes.add(digest)
            id_to_hash[int(doc["faiss_id"])] = digest
    return id_to_hash


async def get_allowed_faiss_ids_for_documents(
    mongo_db: AsyncDatabase,
    owner_id: str,
    document_ids: list[str],
) -> set[int]:
    """Return the set of owner-scoped FAISS IDs belonging to `document_ids`."""
    if not document_ids:
        return set()
    try:
        cursor = mongo_db[DOCUMENT_CHUNKS_COLLECTION].find(
            {"owner_id": owner_id, "document_id": {"$in": list(document_ids)}},
            {"faiss_id": 1},
        )
        docs = await cursor.to_list(length=100000)
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
    return {int(doc["faiss_id"]) for doc in docs if "faiss_id" in doc}


async def delete_chunks_by_document(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
) -> list[int]:
    """Delete all MongoDB chunks for `(document_id, owner_id)` and return their `faiss_id`s."""
    raw_docs = await list_raw_chunks_by_document(mongo_db, document_id, owner_id)
    faiss_ids = [int(doc["faiss_id"]) for doc in raw_docs if "faiss_id" in doc]
    try:
        await mongo_db[DOCUMENT_CHUNKS_COLLECTION].delete_many(
            {"document_id": document_id, "owner_id": owner_id}
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
    return faiss_ids


async def delete_chunks_by_ids(
    mongo_db: AsyncDatabase,
    chunk_ids: list[str],
    owner_id: str,
) -> int:
    """Delete specific chunks by UUID `_id` (primarily for compensating cleanup)."""
    if not chunk_ids:
        return 0
    try:
        res = await mongo_db[DOCUMENT_CHUNKS_COLLECTION].delete_many(
            {"_id": {"$in": list(chunk_ids)}, "owner_id": owner_id}
        )
        return int(res.deleted_count)
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
