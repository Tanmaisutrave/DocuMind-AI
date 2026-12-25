"""Atomic MongoDB counter service for allocating unique signed 64-bit FAISS vector IDs."""

from fastapi import status
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.core.exceptions import AppException
from app.database.indexes import COUNTERS_COLLECTION, DOCUMENT_CHUNKS_COLLECTION

_INT64_MAX: int = (1 << 63) - 1
DOCUMENT_CHUNKS_COUNTER: str = "document_chunks"


async def allocate_faiss_ids(
    mongo_db: AsyncDatabase,
    count: int,
    counter_name: str = DOCUMENT_CHUNKS_COUNTER,
    minimum_seed: int = 0,
) -> list[int]:
    """Atomically allocate `count` contiguous, unique int64 FAISS IDs.

    - Never decrements or reuses allocated IDs even if downstream persistence fails.
    - Safely seeds a missing counter strictly above any existing `document_chunks.faiss_id`
      and `minimum_seed` without resetting an already-populated counter.
    - Retries cleanly if concurrent workers race to initialize a missing counter.
    """
    if count < 0:
        raise AppException(
            message="Counter allocation count must be non-negative.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_counter_count",
        )
    if count == 0:
        return []

    for _attempt in range(5):
        try:
            updated = await mongo_db[COUNTERS_COLLECTION].find_one_and_update(
                {"_id": counter_name},
                {"$inc": {"seq": count}},
                return_document=ReturnDocument.AFTER,
            )
            if updated is not None:
                end_id = int(updated["seq"])
                if end_id > _INT64_MAX:
                    raise AppException(
                        message="FAISS ID counter exceeded signed 64-bit integer range.",
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        code="faiss_id_overflow",
                    )
                start_id = end_id - count + 1
                if start_id < 1:
                    raise AppException(
                        message="Invalid FAISS ID counter sequence state.",
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        code="invalid_counter_state",
                    )
                return list(range(start_id, end_id + 1))

            # Missing counter document: seed strictly above any existing faiss_id.
            existing_top = (
                await mongo_db[DOCUMENT_CHUNKS_COLLECTION]
                .find({}, {"faiss_id": 1})
                .sort("faiss_id", -1)
                .limit(1)
                .to_list(length=1)
            )
            max_existing = int(existing_top[0]["faiss_id"]) if existing_top else 0
            seed_seq = max(0, minimum_seed, max_existing)

            try:
                await mongo_db[COUNTERS_COLLECTION].insert_one(
                    {"_id": counter_name, "seq": seed_seq}
                )
            except DuplicateKeyError:
                # Another concurrent caller initialized the counter first; retry increment.
                continue
        except AppException:
            raise
        except PyMongoError as exc:
            raise AppException(
                message="Database service is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="database_unavailable",
            ) from exc

    raise AppException(
        message="Failed to allocate FAISS vector IDs after concurrent retries.",
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        code="counter_allocation_failed",
    )
