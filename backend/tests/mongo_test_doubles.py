"""PyMongo-faithful async in-memory test doubles for isolated unit testing.

These doubles simulate AsyncDatabase / AsyncCollection contracts including unique
key DuplicateKeyError behavior and configurable PyMongoError failure injection,
without using SQLite as a MongoDB substitute.
"""

from copy import deepcopy
from typing import Any

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.database.indexes import REVOKED_TOKENS_COLLECTION, USERS_COLLECTION


class _DeleteResult:
    def __init__(self, deleted_count: int) -> None:
        self.deleted_count = deleted_count


class _InsertOneResult:
    def __init__(self, inserted_id: Any) -> None:
        self.inserted_id = inserted_id


class _UpdateResult:
    def __init__(self, matched_count: int, modified_count: int) -> None:
        self.matched_count = matched_count
        self.modified_count = modified_count


def _matches_filter(doc: dict[str, Any], flt: dict[str, Any]) -> bool:
    for key, val in flt.items():
        if isinstance(val, dict) and "$ne" in val:
            if doc.get(key) == val["$ne"]:
                return False
        elif doc.get(key) != val:
            return False
    return True


class InMemoryAsyncCollection:
    """Async collection double enforcing unique constraints like MongoDB."""

    def __init__(self, name: str, unique_fields: tuple[str, ...] = ()) -> None:
        self.name = name
        self.unique_fields = unique_fields
        self.docs: list[dict[str, Any]] = []
        self.fail_on_next_op: Exception | None = None
        self.fail_on_delete: Exception | None = None
        self.always_fail_with: Exception | None = None

    def _maybe_fail(self, is_delete: bool = False) -> None:
        if self.always_fail_with is not None:
            raise self.always_fail_with
        if is_delete and self.fail_on_delete is not None:
            exc = self.fail_on_delete
            self.fail_on_delete = None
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
            for field in self.unique_fields:
                if field in candidate and existing.get(field) == candidate.get(field):
                    raise DuplicateKeyError(f"E11000 duplicate key error on {field}")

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

    async def insert_one(self, document: dict[str, Any]) -> _InsertOneResult:
        self._maybe_fail()
        stored = deepcopy(document)
        if "_id" not in stored:
            stored["_id"] = f"oid-{len(self.docs) + 1}"
        self._check_uniques(stored)
        self.docs.append(stored)
        return _InsertOneResult(stored["_id"])

    async def find_one_and_update(
        self,
        flt: dict[str, Any],
        update: dict[str, Any],
        return_document: Any = ReturnDocument.BEFORE,
    ) -> dict[str, Any] | None:
        self._maybe_fail()
        set_fields = update.get("$set", {})
        for idx, doc in enumerate(self.docs):
            if _matches_filter(doc, flt):
                before = deepcopy(doc)
                candidate = deepcopy(doc)
                candidate.update(deepcopy(set_fields))
                self._check_uniques(candidate, ignore_id=doc.get("_id"))
                self.docs[idx] = candidate
                return deepcopy(candidate) if return_document == ReturnDocument.AFTER else before
        return None

    async def update_one(self, flt: dict[str, Any], update: dict[str, Any]) -> _UpdateResult:
        self._maybe_fail()
        set_fields = update.get("$set", {})
        for idx, doc in enumerate(self.docs):
            if _matches_filter(doc, flt):
                candidate = deepcopy(doc)
                candidate.update(deepcopy(set_fields))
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

    async def count_documents(self, flt: dict[str, Any] | None = None) -> int:
        self._maybe_fail()
        if not flt:
            return len(self.docs)
        return sum(1 for doc in self.docs if _matches_filter(doc, flt))


class InMemoryAsyncMongoDatabase:
    """AsyncDatabase double holding `users` and `revoked_tokens` with unique constraints."""

    def __init__(self) -> None:
        self.collections: dict[str, InMemoryAsyncCollection] = {
            USERS_COLLECTION: InMemoryAsyncCollection(USERS_COLLECTION, unique_fields=("email",)),
            REVOKED_TOKENS_COLLECTION: InMemoryAsyncCollection(
                REVOKED_TOKENS_COLLECTION,
                unique_fields=("jti",),
            ),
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
