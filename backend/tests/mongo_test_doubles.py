"""PyMongo-faithful async in-memory test doubles for isolated unit testing.

These doubles simulate AsyncDatabase / AsyncCollection contracts including unique
key DuplicateKeyError behavior and configurable PyMongoError failure injection,
without using SQLite as a MongoDB substitute.
"""

from copy import deepcopy
import re
from typing import Any

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.database.indexes import (
    CHAT_MESSAGES_COLLECTION,
    CHAT_SESSIONS_COLLECTION,
    COUNTERS_COLLECTION,
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_INSIGHTS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENT_SUMMARIES_COLLECTION,
    DOCUMENTS_COLLECTION,
    REVOKED_TOKENS_COLLECTION,
    SUGGESTED_QUESTIONS_COLLECTION,
    USERS_COLLECTION,
)


class _DeleteResult:
    def __init__(self, deleted_count: int) -> None:
        self.deleted_count = deleted_count


class _InsertOneResult:
    def __init__(self, inserted_id: Any) -> None:
        self.inserted_id = inserted_id


class _InsertManyResult:
    def __init__(self, inserted_ids: list[Any]) -> None:
        self.inserted_ids = inserted_ids


class _UpdateResult:
    def __init__(self, matched_count: int, modified_count: int) -> None:
        self.matched_count = matched_count
        self.modified_count = modified_count


def _matches_filter(doc: dict[str, Any], flt: dict[str, Any]) -> bool:
    for key, val in flt.items():
        if isinstance(val, dict):
            if "$ne" in val and doc.get(key) == val["$ne"]:
                return False
            if "$in" in val and doc.get(key) not in val["$in"]:
                return False
            if "$gt" in val and not (doc.get(key) is not None and doc.get(key) > val["$gt"]):
                return False
            if "$regex" in val:
                flags = re.IGNORECASE if "i" in str(val.get("$options", "")) else 0
                if not re.search(str(val["$regex"]), str(doc.get(key, "")), flags):
                    return False
        elif doc.get(key) != val:
            return False
    return True


class _InMemoryAsyncCursor:
    """Async cursor double supporting sort, skip, limit, and to_list."""

    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs
        self._sorts: list[tuple[str, int]] = []
        self._skip = 0
        self._limit: int | None = None

    def sort(self, key_or_list: str | list[tuple[str, int]], direction: int = 1):
        if isinstance(key_or_list, list):
            self._sorts = list(key_or_list)
        else:
            self._sorts = [(key_or_list, direction)]
        return self

    def skip(self, count: int):
        self._skip = max(0, count)
        return self

    def limit(self, count: int):
        self._limit = count if count > 0 else None
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        result = [deepcopy(d) for d in self._docs]
        for field, direction in reversed(self._sorts):
            result.sort(
                key=lambda item: item.get(field),
                reverse=(direction < 0),
            )
        if self._skip:
            result = result[self._skip :]
        cap = self._limit if self._limit is not None else length
        if cap is not None:
            result = result[:cap]
        return result


class InMemoryAsyncCollection:
    """Async collection double enforcing single and compound unique constraints like MongoDB."""

    def __init__(
        self,
        name: str,
        unique_fields: tuple[str | tuple[str, ...], ...] = (),
    ) -> None:
        self.name = name
        self.unique_fields = unique_fields
        self.docs: list[dict[str, Any]] = []
        self.fail_on_next_op: Exception | None = None
        self.fail_on_delete: Exception | None = None
        self.fail_on_insert_many: Exception | None = None
        self.always_fail_with: Exception | None = None

    def _maybe_fail(
        self,
        *,
        is_delete: bool = False,
        is_insert_many: bool = False,
    ) -> None:
        if self.always_fail_with is not None:
            raise self.always_fail_with
        if is_delete and self.fail_on_delete is not None:
            exc = self.fail_on_delete
            self.fail_on_delete = None
            raise exc
        if is_insert_many and self.fail_on_insert_many is not None:
            exc = self.fail_on_insert_many
            self.fail_on_insert_many = None
            raise exc
        if self.fail_on_next_op is not None:
            exc = self.fail_on_next_op
            self.fail_on_next_op = None
            raise exc

    def _check_uniques(self, candidate: dict[str, Any], ignore_id: Any = None) -> None:
        for existing in self.docs:
            if ignore_id is not None and existing.get("_id") == ignore_id:
                continue
            if candidate.get("_id") is not None and existing.get("_id") == candidate.get("_id"):
                raise DuplicateKeyError("E11000 duplicate key error on _id")
            for spec in self.unique_fields:
                if isinstance(spec, tuple):
                    if all(k in candidate and k in existing and existing[k] == candidate[k] for k in spec):
                        raise DuplicateKeyError(f"E11000 duplicate key error on {spec}")
                elif spec in candidate and existing.get(spec) == candidate.get(spec):
                    raise DuplicateKeyError(f"E11000 duplicate key error on {spec}")

    async def find_one(
        self,
        flt: dict[str, Any],
        projection: dict[str, int] | None = None,
    ) -> dict[str, Any] | None:
        self._maybe_fail()
        for doc in self.docs:
            if _matches_filter(doc, flt):
                copied = deepcopy(doc)
                if projection:
                    keys = {k for k, v in projection.items() if v}
                    keys.add("_id")
                    return {k: v for k, v in copied.items() if k in keys}
                return copied
        return None

    def find(
        self,
        flt: dict[str, Any] | None = None,
        projection: dict[str, int] | None = None,
    ) -> _InMemoryAsyncCursor:
        self._maybe_fail()
        matched: list[dict[str, Any]] = []
        active_flt = flt or {}
        for doc in self.docs:
            if _matches_filter(doc, active_flt):
                copied = deepcopy(doc)
                if projection:
                    keys = {k for k, v in projection.items() if v}
                    keys.add("_id")
                    copied = {k: v for k, v in copied.items() if k in keys}
                matched.append(copied)
        return _InMemoryAsyncCursor(matched)

    async def insert_one(self, document: dict[str, Any]) -> _InsertOneResult:
        self._maybe_fail()
        stored = deepcopy(document)
        if "_id" not in stored:
            stored["_id"] = f"oid-{len(self.docs) + 1}"
        self._check_uniques(stored)
        self.docs.append(stored)
        return _InsertOneResult(stored["_id"])

    async def insert_many(
        self,
        documents: list[dict[str, Any]],
        ordered: bool = True,
    ) -> _InsertManyResult:
        _ = ordered
        self._maybe_fail(is_insert_many=True)
        inserted_ids: list[Any] = []
        for item in documents:
            stored = deepcopy(item)
            if "_id" not in stored:
                stored["_id"] = f"oid-{len(self.docs) + 1}"
            self._check_uniques(stored)
            self.docs.append(stored)
            inserted_ids.append(stored["_id"])
        return _InsertManyResult(inserted_ids)

    async def find_one_and_update(
        self,
        flt: dict[str, Any],
        update: dict[str, Any],
        return_document: Any = ReturnDocument.BEFORE,
        upsert: bool = False,
    ) -> dict[str, Any] | None:
        self._maybe_fail()
        set_fields = update.get("$set", {})
        set_on_insert_fields = update.get("$setOnInsert", {})
        inc_fields = update.get("$inc", {})
        for idx, doc in enumerate(self.docs):
            if _matches_filter(doc, flt):
                before = deepcopy(doc)
                candidate = deepcopy(doc)
                candidate.update(deepcopy(set_fields))
                for k, delta in inc_fields.items():
                    candidate[k] = int(candidate.get(k, 0)) + int(delta)
                self._check_uniques(candidate, ignore_id=doc.get("_id"))
                self.docs[idx] = candidate
                return deepcopy(candidate) if return_document == ReturnDocument.AFTER else before
        if upsert:
            candidate = deepcopy(flt)
            candidate.update(deepcopy(set_on_insert_fields))
            candidate.update(deepcopy(set_fields))
            for k, delta in inc_fields.items():
                candidate[k] = int(candidate.get(k, 0)) + int(delta)
            self._check_uniques(candidate)
            self.docs.append(candidate)
            return deepcopy(candidate) if return_document == ReturnDocument.AFTER else None
        return None

    async def update_one(self, flt: dict[str, Any], update: dict[str, Any]) -> _UpdateResult:
        self._maybe_fail()
        set_fields = update.get("$set", {})
        inc_fields = update.get("$inc", {})
        for idx, doc in enumerate(self.docs):
            if _matches_filter(doc, flt):
                candidate = deepcopy(doc)
                candidate.update(deepcopy(set_fields))
                for k, delta in inc_fields.items():
                    candidate[k] = int(candidate.get(k, 0)) + int(delta)
                self._check_uniques(candidate, ignore_id=doc.get("_id"))
                self.docs[idx] = candidate
                return _UpdateResult(1, 1)
        return _UpdateResult(0, 0)

    async def delete_one(self, flt: dict[str, Any]) -> _DeleteResult:
        self._maybe_fail(is_delete=True)
        for idx, doc in enumerate(self.docs):
            if _matches_filter(doc, flt):
                self.docs.pop(idx)
                return _DeleteResult(1)
        return _DeleteResult(0)

    async def delete_many(self, flt: dict[str, Any]) -> _DeleteResult:
        self._maybe_fail(is_delete=True)
        kept: list[dict[str, Any]] = []
        removed = 0
        for doc in self.docs:
            if _matches_filter(doc, flt):
                removed += 1
            else:
                kept.append(doc)
        self.docs = kept
        return _DeleteResult(removed)

    async def count_documents(self, flt: dict[str, Any] | None = None) -> int:
        self._maybe_fail()
        if not flt:
            return len(self.docs)
        return sum(1 for doc in self.docs if _matches_filter(doc, flt))


class InMemoryAsyncMongoDatabase:
    """AsyncDatabase double holding MongoDB collections with unique constraints."""

    def __init__(self) -> None:
        self.collections: dict[str, InMemoryAsyncCollection] = {
            USERS_COLLECTION: InMemoryAsyncCollection(
                USERS_COLLECTION,
                unique_fields=("email",),
            ),
            REVOKED_TOKENS_COLLECTION: InMemoryAsyncCollection(
                REVOKED_TOKENS_COLLECTION,
                unique_fields=("jti",),
            ),
            DOCUMENTS_COLLECTION: InMemoryAsyncCollection(
                DOCUMENTS_COLLECTION,
                unique_fields=("stored_filename",),
            ),
            DOCUMENT_PAGES_COLLECTION: InMemoryAsyncCollection(
                DOCUMENT_PAGES_COLLECTION,
                unique_fields=(("document_id", "page_number"),),
            ),
            DOCUMENT_CHUNKS_COLLECTION: InMemoryAsyncCollection(
                DOCUMENT_CHUNKS_COLLECTION,
                unique_fields=("faiss_id", ("document_id", "chunk_index")),
            ),
            DOCUMENT_SUMMARIES_COLLECTION: InMemoryAsyncCollection(
                DOCUMENT_SUMMARIES_COLLECTION,
                unique_fields=(("document_id", "summary_type"),),
            ),
            DOCUMENT_INSIGHTS_COLLECTION: InMemoryAsyncCollection(
                DOCUMENT_INSIGHTS_COLLECTION,
                unique_fields=("document_id",),
            ),
            SUGGESTED_QUESTIONS_COLLECTION: InMemoryAsyncCollection(
                SUGGESTED_QUESTIONS_COLLECTION,
                unique_fields=(("document_id", "question_hash"),),
            ),
            CHAT_SESSIONS_COLLECTION: InMemoryAsyncCollection(CHAT_SESSIONS_COLLECTION),
            CHAT_MESSAGES_COLLECTION: InMemoryAsyncCollection(CHAT_MESSAGES_COLLECTION),
            COUNTERS_COLLECTION: InMemoryAsyncCollection(COUNTERS_COLLECTION),
        }

    def __getitem__(self, name: str) -> InMemoryAsyncCollection:
        if name not in self.collections:
            self.collections[name] = InMemoryAsyncCollection(name)
        return self.collections[name]

    def __getattr__(self, name: str) -> InMemoryAsyncCollection:
        return self[name]

    def fail_all(self, exc: Exception | None = None) -> None:
        target = exc or PyMongoError("Simulated unavailable MongoDB")
        for coll in self.collections.values():
            coll.always_fail_with = target

    def clear_failures(self) -> None:
        for coll in self.collections.values():
            coll.always_fail_with = None
            coll.fail_on_next_op = None
            coll.fail_on_delete = None
            coll.fail_on_insert_many = None
