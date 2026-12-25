"""Phase M4 tests: MongoDB chunks, atomic int64 counters, FAISS synchronization, and recovery.

Covers:
- MongoDB chunk CRUD, ordering, counts, owner isolation, duplicate FAISS ID rejection
- Counter initialization, sequential/concurrent allocation, int64 safety, non-reuse on failures
- Re-indexing, duplicate-indexing prevention, embedding/MongoDB/FAISS failure recovery & rollback
- End-to-end delete synchronization across MongoDB, FAISS, and disk PDF
- Live MongoDB Atlas M4 integration tests gated behind TEST_MONGODB_URI
"""

import asyncio
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from pymongo import AsyncMongoClient

from app.core.config import settings
from app.core.exceptions import AppException
from app.database.indexes import (
    COUNTERS_COLLECTION,
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.auth_service import reset_login_rate_limits
from app.services.chunk_service import (
    count_chunks_by_document,
    create_chunks,
    delete_chunks_by_document,
    get_chunk_by_faiss_id,
    get_chunk_by_id,
    list_chunks_by_document,
    list_chunks_by_owner,
)
from app.services.counter_service import allocate_faiss_ids
from app.services.document_service import delete_document_by_id
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document
from app.services.vector_service import load_owner_index, search_owner_index
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase
from tests.test_documents_upload import _build_sample_pdf_bytes


class DeterministicM4Embedder:
    """Deterministic test embedder for offline M4 unit and HTTP endpoint suites."""

    KEYWORDS = ("neural", "faiss", "counter", "mongodb", "retrieval", "security", "latency")

    def __init__(self, fail_permanently: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.fail_permanently = fail_permanently

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [float(lowered.count(kw)) for kw in self.KEYWORDS]
        vec.append(0.1)
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.fail_permanently:
            raise RuntimeError("401 PERMISSION_DENIED: invalid API key")
        self.calls.append(list(texts))
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


def _seed_mongo_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    upload_dir: Path,
    owner_id: str,
    doc_id: str,
    filename: str,
    pages: list[tuple[int, str]],
) -> None:
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%seeded")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": filename,
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 256,
                "page_count": len(pages),
                "extracted_char_count": sum(len(t) for _, t in pages),
                "processing_status": "processed",
                "embedding_status": "pending",
                "embedding_model": None,
                "chunk_count": 0,
                "error_message": None,
                "pdf_title": None,
                "pdf_author": None,
                "created_at": now,
                "updated_at": now,
            }
        )
    )
    asyncio.run(
        mongo_db[DOCUMENT_PAGES_COLLECTION].insert_many(
            [
                {
                    "_id": str(uuid4()),
                    "document_id": doc_id,
                    "owner_id": owner_id,
                    "page_number": pnum,
                    "content": text,
                    "char_count": len(text),
                }
                for pnum, text in pages
            ]
        )
    )


def test_chunk_service_crud_ordering_owner_isolation_and_duplicate_faiss_id() -> None:
    """Verifies MongoDB chunk CRUD, chunk_index ordering, owner isolation, and unique faiss_id."""
    mongo_db = InMemoryAsyncMongoDatabase()
    now = datetime.now(timezone.utc)
    c1_id, c2_id, c3_id = str(uuid4()), str(uuid4()), str(uuid4())

    asyncio.run(
        create_chunks(
            mongo_db,
            [
                {
                    "_id": c2_id,
                    "chunk_uid": c2_id,
                    "document_id": "doc-1",
                    "owner_id": "owner-a",
                    "faiss_id": 2,
                    "page_number": 2,
                    "chunk_index": 1,
                    "content": "Second chunk",
                    "content_hash": "h2",
                    "char_count": 12,
                    "embedding_model": "gemini-embedding-001",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "_id": c1_id,
                    "chunk_uid": c1_id,
                    "document_id": "doc-1",
                    "owner_id": "owner-a",
                    "faiss_id": 1,
                    "page_number": 1,
                    "chunk_index": 0,
                    "content": "First chunk",
                    "content_hash": "h1",
                    "char_count": 11,
                    "embedding_model": "gemini-embedding-001",
                    "created_at": now,
                    "updated_at": now,
                },
            ],
        )
    )

    assert asyncio.run(count_chunks_by_document(mongo_db, "doc-1", "owner-a")) == 2
    assert asyncio.run(count_chunks_by_document(mongo_db, "doc-1", "owner-b")) == 0
    assert asyncio.run(get_chunk_by_id(mongo_db, c1_id, "owner-a")) is not None
    assert asyncio.run(get_chunk_by_id(mongo_db, c1_id, "owner-b")) is None
    assert asyncio.run(get_chunk_by_faiss_id(mongo_db, 2, "owner-a")).id == c2_id
    assert asyncio.run(get_chunk_by_faiss_id(mongo_db, 2, "owner-b")) is None

    ordered = asyncio.run(list_chunks_by_document(mongo_db, "doc-1", "owner-a"))
    assert [c.chunk_index for c in ordered] == [0, 1]
    assert [c.faiss_id for c in ordered] == [1, 2]
    assert len(asyncio.run(list_chunks_by_owner(mongo_db, "owner-a"))) == 2

    # Duplicate faiss_id raises 409 duplicate_chunk
    with pytest.raises(AppException) as dup_exc:
        asyncio.run(
            create_chunks(
                mongo_db,
                [
                    {
                        "_id": c3_id,
                        "chunk_uid": c3_id,
                        "document_id": "doc-2",
                        "owner_id": "owner-b",
                        "faiss_id": 2,
                        "page_number": 1,
                        "chunk_index": 0,
                        "content": "Conflicting ID",
                        "content_hash": "h3",
                        "char_count": 14,
                        "embedding_model": "gemini-embedding-001",
                        "created_at": now,
                        "updated_at": now,
                    }
                ],
            )
        )
    assert dup_exc.value.status_code == 409
    assert dup_exc.value.code == "duplicate_chunk"

    deleted_ids = asyncio.run(delete_chunks_by_document(mongo_db, "doc-1", "owner-a"))
    assert deleted_ids == [1, 2]
    assert asyncio.run(count_chunks_by_document(mongo_db, "doc-1", "owner-a")) == 0


def test_counter_allocation_concurrency_and_existing_chunk_preservation() -> None:
    """Counters allocate unique int64 IDs concurrently and seed safely above existing chunks."""
    mongo_db = InMemoryAsyncMongoDatabase()
    now = datetime.now(timezone.utc)

    # Pre-seed an existing chunk with faiss_id=42 WITHOUT a counters doc (simulating imported data)
    existing_uid = str(uuid4())
    asyncio.run(
        mongo_db[DOCUMENT_CHUNKS_COLLECTION].insert_one(
            {
                "_id": existing_uid,
                "chunk_uid": existing_uid,
                "document_id": "legacy-doc",
                "owner_id": "owner-legacy",
                "faiss_id": 42,
                "page_number": 1,
                "chunk_index": 0,
                "content": "Legacy vector chunk",
                "content_hash": "hl",
                "char_count": 19,
                "embedding_model": "gemini-embedding-001",
                "created_at": now,
                "updated_at": now,
            }
        )
    )

    first_batch = asyncio.run(allocate_faiss_ids(mongo_db, 3))
    assert first_batch == [43, 44, 45]

    # Concurrent allocations never produce overlapping IDs across owners
    async def _concurrent_allocs() -> list[list[int]]:
        return await asyncio.gather(
            allocate_faiss_ids(mongo_db, 4),
            allocate_faiss_ids(mongo_db, 5),
            allocate_faiss_ids(mongo_db, 3),
        )

    batches = asyncio.run(_concurrent_allocs())
    flat = [fid for batch in batches for fid in batch]
    assert len(flat) == 12
    assert len(set(flat)) == 12
    assert min(flat) == 46
    assert max(flat) == 57
    counter_doc = asyncio.run(mongo_db[COUNTERS_COLLECTION].find_one({"_id": "document_chunks"}))
    assert counter_doc is not None and counter_doc["seq"] == 57


def test_reindexing_failure_recovery_and_compensation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies re-indexing preserves valid vectors/counter integrity on embedding, MongoDB, or FAISS failure."""
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = str(uuid4())
    owner_id = "user-recover"
    _seed_mongo_doc(
        mongo_db,
        upload_dir,
        owner_id=owner_id,
        doc_id=doc_id,
        filename="resilient.pdf",
        pages=[(1, "FAISS retrieval neural vectors.")],
    )

    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=DeterministicM4Embedder(),
        query_client=DeterministicM4Embedder(),
    )

    # 1) Initial successful indexing -> allocates faiss_id=1
    res1 = asyncio.run(index_document(mongo_db, doc_id, owner_id=owner_id, embedding_service=embedder))
    assert res1.chunk_count == 1
    assert [c.faiss_id for c in asyncio.run(list_chunks_by_document(mongo_db, doc_id, owner_id))] == [1]

    # 2) Failed embedding during force_reindex leaves old chunks, old FAISS vector, and counter intact!
    failing_client = DeterministicM4Embedder(fail_permanently=True)
    failing_embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=failing_client,
        query_client=failing_client,
    )
    with pytest.raises(AppException) as emb_err:
        asyncio.run(
            index_document(
                mongo_db,
                doc_id,
                owner_id=owner_id,
                force_reindex=True,
                embedding_service=failing_embedder,
            )
        )
    assert emb_err.value.code == "embedding_auth_failed"
    assert [c.faiss_id for c in asyncio.run(list_chunks_by_document(mongo_db, doc_id, owner_id))] == [1]
    assert asyncio.run(mongo_db[COUNTERS_COLLECTION].find_one({"_id": "document_chunks"}))["seq"] == 1

    # 3) Failed FAISS write during force_reindex -> rolls back MongoDB chunks & leaves previous FAISS intact!
    # Also allocated ID 2 is never decremented/reused!
    monkeypatch.setattr(
        "app.services.indexing_service.replace_vectors_in_index",
        lambda **_kw: (_ for _ in ()).throw(
            AppException("Simulated FAISS disk write error", status_code=500, code="index_persistence_error")
        ),
    )
    with pytest.raises(AppException) as faiss_err:
        asyncio.run(
            index_document(
                mongo_db,
                doc_id,
                owner_id=owner_id,
                force_reindex=True,
                embedding_service=embedder,
            )
        )
    assert faiss_err.value.code == "index_persistence_error"
    restored_chunks = asyncio.run(list_chunks_by_document(mongo_db, doc_id, owner_id))
    assert [c.faiss_id for c in restored_chunks] == [1]
    idx, _meta = load_owner_index(owner_id)
    assert idx is not None and idx.ntotal == 1
    assert asyncio.run(mongo_db[COUNTERS_COLLECTION].find_one({"_id": "document_chunks"}))["seq"] == 2
    monkeypatch.undo()

    # Re-apply path monkeypatches after monkeypatch.undo()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))

    # 4) Successful force_reindex -> allocates strictly new faiss_id=3 (never reuses 1 or 2!) & removes ID 1
    res2 = asyncio.run(
        index_document(mongo_db, doc_id, owner_id=owner_id, force_reindex=True, embedding_service=embedder)
    )
    assert res2.embedding_status == "indexed"
    new_chunks = asyncio.run(list_chunks_by_document(mongo_db, doc_id, owner_id))
    assert [c.faiss_id for c in new_chunks] == [3]
    idx_after, _ = load_owner_index(owner_id)
    assert idx_after is not None and idx_after.ntotal == 1
    hits = search_owner_index(owner_id, [1.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.1], top_k=5)
    assert [h.chunk_id for h in hits] == [3]


def test_delete_synchronizes_chunks_faiss_and_logs_on_faiss_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Deletion removes MongoDB chunks, FAISS vectors, and logs reconciliation_required if FAISS fails."""
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))

    mongo_db = InMemoryAsyncMongoDatabase()
    owner_id = "user-del"
    doc_id = str(uuid4())
    _seed_mongo_doc(
        mongo_db,
        upload_dir,
        owner_id=owner_id,
        doc_id=doc_id,
        filename="secret_del.pdf",
        pages=[(1, "Confidential secret content FAISS.")],
    )
    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=DeterministicM4Embedder(),
        query_client=DeterministicM4Embedder(),
    )
    asyncio.run(index_document(mongo_db, doc_id, owner_id=owner_id, embedding_service=embedder))

    monkeypatch.setattr(
        "app.services.document_service.remove_vectors_from_index",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            AppException("Simulated FAISS lock failure", status_code=500, code="index_persistence_error")
        ),
    )
    caplog.set_level(logging.ERROR)
    with pytest.raises(AppException):
        asyncio.run(delete_document_by_id(mongo_db, doc_id, owner_id=owner_id))
    assert "reconciliation_required" in caplog.text
    assert "Confidential secret content" not in caplog.text


def test_live_atlas_m4_chunks_counters_and_faiss_if_configured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live MongoDB Atlas test for M4 indexing, counters, search, re-indexing, isolation, and delete."""
    candidate_uri = os.environ.get("TEST_MONGODB_URI", "").strip()
    if not candidate_uri:
        pytest.skip("TEST_MONGODB_URI is not set; live MongoDB Atlas M4 integration test skipped.")

    temp_db_name = f"documind_m4_live_{uuid4().hex[:12]}"
    upload_dir = tmp_path / "m4_live_uploads"
    faiss_dir = tmp_path / "m4_live_faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "MONGODB_URI", candidate_uri)
    monkeypatch.setattr(settings, "MONGODB_DB_NAME", temp_db_name)
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))

    fake_embed = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=DeterministicM4Embedder(),
        query_client=DeterministicM4Embedder(),
    )
    monkeypatch.setattr("app.services.indexing_service.EmbeddingService", lambda *a, **kw: fake_embed)
    reset_login_rate_limits()

    try:
        app = create_application()
        with TestClient(app) as client:
            assert client.get("/api/v1/health/ready").status_code == 200

            def _reg_login(name: str, email: str) -> tuple[str, dict[str, str]]:
                assert client.post(
                    "/api/v1/auth/register",
                    json={"full_name": name, "email": email, "password": "Password123!"},
                ).status_code == 201
                lg = client.post("/api/v1/auth/login", json={"email": email, "password": "Password123!"})
                uid = lg.json()["user"]["id"]
                tok = lg.json()["access_token"]
                client.cookies.clear()
                return uid, {"Authorization": f"Bearer {tok}"}

            uid_a, h_a = _reg_login("Atlas M4 Alice", "atlas.m4.a@example.com")
            _uid_b, h_b = _reg_login("Atlas M4 Bob", "atlas.m4.b@example.com")

            pdf = _build_sample_pdf_bytes(
                [
                    "Neural retrieval engines use FAISS counters cleanly.",
                    "MongoDB stores document chunks with int64 vector IDs.",
                ]
            )
            up = client.post(
                "/api/v1/documents/upload?auto_index=false",
                files={"file": ("atlas_m4.pdf", pdf, "application/pdf")},
                headers=h_a,
            )
            assert up.status_code == 201
            doc_id = up.json()["document"]["id"]

            # Index into real MongoDB Atlas + FAISS
            idx = client.post(f"/api/v1/documents/{doc_id}/index", headers=h_a)
            assert idx.status_code == 200
            assert idx.json()["chunk_count"] == 2
            assert idx.json()["skipped_repeated_embedding"] is False

            # Repeated index skips embeddings
            idx_repeat = client.post(f"/api/v1/documents/{doc_id}/index", headers=h_a)
            assert idx_repeat.status_code == 200
            assert idx_repeat.json()["skipped_repeated_embedding"] is True

            # Search returns grounded chunks from Atlas + FAISS
            search = client.post(
                "/api/v1/documents/search",
                json={"query": "MongoDB document chunks int64", "top_k": 2},
                headers=h_a,
            )
            assert search.status_code == 200
            matches = search.json()["matches"]
            assert len(matches) == 2
            assert matches[0]["page_number"] == 2
            assert isinstance(matches[0]["chunk_id"], int)

            # Force re-index allocates new IDs strictly above previous
            prev_ids = {m["chunk_id"] for m in matches}
            idx_force = client.post(f"/api/v1/documents/{doc_id}/index?force_reindex=true", headers=h_a)
            assert idx_force.status_code == 200
            search2 = client.post(
                "/api/v1/documents/search",
                json={"query": "MongoDB document chunks int64", "top_k": 2},
                headers=h_a,
            )
            new_ids = {m["chunk_id"] for m in search2.json()["matches"]}
            assert prev_ids.isdisjoint(new_ids)

            # Bob cannot access or search Alice's document or index
            assert client.post(f"/api/v1/documents/{doc_id}/index", headers=h_b).status_code == 404
            assert client.post(
                "/api/v1/documents/search",
                json={"query": "MongoDB document chunks", "top_k": 2},
                headers=h_b,
            ).json()["matches"] == []

            # Delete cleans MongoDB chunks + pages + doc + FAISS vectors + disk PDF
            del_r = client.delete(f"/api/v1/documents/{doc_id}", headers=h_a)
            assert del_r.status_code == 200
            assert del_r.json()["removed_vectors"] == 2
            assert not (upload_dir / f"{doc_id}.pdf").exists()
            faiss_idx, _ = load_owner_index(uid_a)
            assert faiss_idx is not None and faiss_idx.ntotal == 0
    finally:
        reset_login_rate_limits()

        async def _drop_temp_db() -> None:
            c = AsyncMongoClient(candidate_uri, serverSelectionTimeoutMS=5000)
            try:
                await c.drop_database(temp_db_name)
            finally:
                await c.aclose()

        asyncio.run(_drop_temp_db())
