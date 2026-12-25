"""Dedicated M5 test suite for MongoDB RAG, persistent chat history, compensation, and Atlas integration."""

import asyncio
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
import pytest
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from app.api.v1.endpoints.chat import get_rag_service
from app.core.config import settings
from app.core.dependencies import get_current_owner_id
from app.database.indexes import (
    CHAT_MESSAGES_COLLECTION,
    CHAT_SESSIONS_COLLECTION,
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENTS_COLLECTION,
    ensure_indexes,
)
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.chat_history_service import send_session_message
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document
from app.services.rag_service import RagService
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


class M5DeterministicEmbedder:
    """Deterministic keyword-projection embedder for M5 offline and Atlas tests."""

    KEYWORDS = ("neural", "accuracy", "faiss", "mongodb", "security", "latency")

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [float(lowered.count(k)) for k in self.KEYWORDS]
        vec.append(0.1)
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class M5MockChatClient:
    """Configurable deterministic Gemini chat double."""

    def __init__(
        self,
        response_factory=None,
        permanent_error: Exception | None = None,
    ) -> None:
        self.response_factory = response_factory
        self.permanent_error = permanent_error
        self.calls: list[list] = []

    def invoke(self, messages) -> AIMessage:
        self.calls.append(list(messages))
        if self.permanent_error is not None:
            raise self.permanent_error
        if self.response_factory is not None:
            payload = self.response_factory(messages)
            return AIMessage(content=json.dumps(payload))
        return AIMessage(
            content=json.dumps(
                {
                    "answer": "Neural retrieval with FAISS and MongoDB provides grounded citations.",
                    "cited_chunk_ids": [],
                    "insufficient_context": False,
                }
            )
        )


@pytest.fixture
def m5_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[InMemoryAsyncMongoDatabase, Path, Path], None, None]:
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    yield InMemoryAsyncMongoDatabase(), upload_dir, faiss_dir


async def _seed_mongo_doc_and_index(
    mongo_db,
    upload_dir: Path,
    owner_id: str,
    doc_id: str,
    filename: str,
    pages: list[tuple[int, str]],
    embedder: EmbeddingService,
) -> list[int]:
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%m5test")
    now = datetime.now(timezone.utc)
    await mongo_db[DOCUMENTS_COLLECTION].insert_one(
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
            "created_at": now,
            "updated_at": now,
        }
    )
    await mongo_db[DOCUMENT_PAGES_COLLECTION].insert_many(
        [
            {
                "_id": str(uuid4()),
                "document_id": doc_id,
                "owner_id": owner_id,
                "page_number": pnum,
                "content": text,
                "char_count": len(text),
                "created_at": now,
            }
            for pnum, text in pages
        ]
    )
    await index_document(mongo_db, doc_id, owner_id=owner_id, embedding_service=embedder)
    chunks = await mongo_db[DOCUMENT_CHUNKS_COLLECTION].find(
        {"document_id": doc_id, "owner_id": owner_id}
    ).to_list(length=50)
    return [int(c["faiss_id"]) for c in chunks]


def _make_client(
    mongo_db: InMemoryAsyncMongoDatabase,
    rag_service: RagService,
    owner_ref: dict[str, str],
) -> TestClient:
    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: mongo_db
    app.dependency_overrides[get_current_owner_id] = lambda: owner_ref["owner_id"]
    app.dependency_overrides[get_rag_service] = lambda: rag_service
    return TestClient(app)


def test_m5_chat_sessions_crud_pagination_and_cascade(
    m5_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Tests session creation, activity/updated ordering, pagination, rename, and cascade delete."""
    mongo_db, _, _ = m5_env
    owner_ref = {"owner_id": "owner-m5-1"}
    rag = RagService(
        chat_model_name="gemini-3.6-flash",
        embedding_service=EmbeddingService(
            model_name="gemini-embedding-001",
            document_client=M5DeterministicEmbedder(),
            query_client=M5DeterministicEmbedder(),
        ),
        chat_client=M5MockChatClient(),
    )

    with _make_client(mongo_db, rag, owner_ref) as client:
        # 1. Create three sessions cleanly, rejecting client-supplied owner_id attempts silently/safely
        r1 = client.post(
            "/api/v1/chat/sessions",
            json={"title": "Session One", "document_ids": ["doc-1"]},
        )
        r2 = client.post(
            "/api/v1/chat/sessions",
            json={"title": "Session Two"},
        )
        r3 = client.post(
            "/api/v1/chat/sessions",
            json={"title": "Session Three"},
        )
        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r3.status_code == 201
        s1_id = r1.json()["id"]
        s2_id = r2.json()["id"]
        s3_id = r3.json()["id"]
        assert r1.json()["document_ids"] == ["doc-1"]

        # Ensure deterministic updated_at timestamps for ordering verification
        base = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        asyncio.run(
            mongo_db[CHAT_SESSIONS_COLLECTION].update_one(
                {"_id": s1_id},
                {"$set": {"updated_at": base, "last_activity_at": base}},
            )
        )
        asyncio.run(
            mongo_db[CHAT_SESSIONS_COLLECTION].update_one(
                {"_id": s2_id},
                {"$set": {"updated_at": base + timedelta(seconds=10), "last_activity_at": base + timedelta(seconds=10)}},
            )
        )
        asyncio.run(
            mongo_db[CHAT_SESSIONS_COLLECTION].update_one(
                {"_id": s3_id},
                {"$set": {"updated_at": base + timedelta(seconds=20), "last_activity_at": base + timedelta(seconds=20)}},
            )
        )

        # 2. Bounded session listing pagination (ordered by updated_at desc)
        page1 = client.get("/api/v1/chat/sessions?limit=2&offset=0")
        page2 = client.get("/api/v1/chat/sessions?limit=2&offset=2")
        assert page1.status_code == 200
        assert page1.json()["total"] == 3
        assert [item["id"] for item in page1.json()["items"]] == [s3_id, s2_id]
        assert [item["id"] for item in page2.json()["items"]] == [s1_id]

        # 3. Rename
        renamed = client.patch(
            f"/api/v1/chat/sessions/{s1_id}",
            json={"title": "Renamed Session One"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Renamed Session One"

        # 4. Seed 4 messages in s1 with equal timestamps to verify deterministic (created_at, _id) sort & pagination
        same_ts = datetime(2026, 1, 2, 10, 0, 0, tzinfo=timezone.utc)
        for idx, msg_id in enumerate(
            [
                "01950000-0000-7000-8000-000000000001",
                "01950000-0000-7000-8000-000000000002",
                "01950000-0000-7000-8000-000000000003",
                "01950000-0000-7000-8000-000000000004",
            ]
        ):
            asyncio.run(
                mongo_db[CHAT_MESSAGES_COLLECTION].insert_one(
                    {
                        "_id": msg_id,
                        "session_id": s1_id,
                        "owner_id": "owner-m5-1",
                        "role": "user" if idx % 2 == 0 else "assistant",
                        "content": f"Message {idx + 1}",
                        "citations": [],
                        "document_ids": [],
                        "model_name": None if idx % 2 == 0 else "gemini-3.6-flash",
                        "insufficient_context": False,
                        "created_at": same_ts,
                    }
                )
            )
        asyncio.run(
            mongo_db[CHAT_SESSIONS_COLLECTION].update_one(
                {"_id": s1_id},
                {"$set": {"message_count": 4}},
            )
        )

        detail_p1 = client.get(f"/api/v1/chat/sessions/{s1_id}?limit=2&offset=0")
        detail_p2 = client.get(f"/api/v1/chat/sessions/{s1_id}?limit=2&offset=2")
        assert detail_p1.status_code == 200
        assert detail_p1.json()["total_messages"] == 4
        assert detail_p1.json()["limit"] == 2
        assert detail_p1.json()["offset"] == 0
        assert [m["content"] for m in detail_p1.json()["messages"]] == ["Message 1", "Message 2"]
        assert [m["content"] for m in detail_p2.json()["messages"]] == ["Message 3", "Message 4"]

        # 5. Cascade delete removes session and all its messages
        deleted = client.delete(f"/api/v1/chat/sessions/{s1_id}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted_id"] == s1_id
        assert asyncio.run(mongo_db[CHAT_SESSIONS_COLLECTION].find_one({"_id": s1_id})) is None
        assert asyncio.run(mongo_db[CHAT_MESSAGES_COLLECTION].count_documents({"session_id": s1_id})) == 0


def test_m5_send_message_persistence_ownership_and_compensation(
    m5_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Tests RAG persistence, cross-user isolation, mid-flight failures, and compensating cleanup."""
    mongo_db, upload_dir, _ = m5_env
    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=M5DeterministicEmbedder(),
        query_client=M5DeterministicEmbedder(),
    )
    chunk_ids = asyncio.run(
        _seed_mongo_doc_and_index(
            mongo_db,
            upload_dir,
            owner_id="owner-alpha",
            doc_id="f5001111-1111-1111-1111-111111111111",
            filename="alpha_rag.pdf",
            pages=[(2, "Neural retrieval and FAISS security improve accuracy.")],
            embedder=embedder,
        )
    )

    chat_client = M5MockChatClient(
        response_factory=lambda _m: {
            "answer": "Neural retrieval and FAISS security improve accuracy.",
            "cited_chunk_ids": chunk_ids[:1],
            "insufficient_context": False,
        }
    )
    rag = RagService(
        chat_model_name="gemini-3.6-flash",
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=chat_client,
    )
    owner_ref = {"owner_id": "owner-alpha"}

    with _make_client(mongo_db, rag, owner_ref) as client:
        sess = client.post("/api/v1/chat/sessions", json={}).json()
        sid = sess["id"]

        # 1. Valid RAG turn persists user + assistant messages, citations, and updates session metadata
        turn = client.post(
            f"/api/v1/chat/sessions/{sid}/messages",
            json={
                "question": "How does FAISS security improve neural accuracy?",
                "document_ids": ["f5001111-1111-1111-1111-111111111111"],
            },
        )
        assert turn.status_code == 200
        body = turn.json()
        assert body["session"]["message_count"] == 2
        assert body["session"]["document_ids"] == ["f5001111-1111-1111-1111-111111111111"]
        assert isinstance(body["user_message"]["id"], str)
        assert body["assistant_message"]["citations"][0]["page_number"] == 2
        assert body["assistant_message"]["citations"][0]["chunk_id"] == chunk_ids[0]

        # 2. Failure during RAG (Gemini rate limit) triggers compensating deletion of pending user message
        rag_fail = RagService(
            chat_model_name="gemini-3.6-flash",
            similarity_threshold=0.1,
            embedding_service=embedder,
            chat_client=M5MockChatClient(
                permanent_error=RuntimeError("429 RESOURCE_EXHAUSTED: transient limit")
            ),
        )
        before_count = asyncio.run(
            mongo_db[CHAT_MESSAGES_COLLECTION].count_documents({"session_id": sid})
        )
        with pytest.raises(Exception) as exc_info:
            asyncio.run(
                send_session_message(
                    mongo_db=mongo_db,
                    session_id=sid,
                    owner_id="owner-alpha",
                    question="How does FAISS security improve neural accuracy SECRET_MARKER?",
                    document_ids=["f5001111-1111-1111-1111-111111111111"],
                    ask_all=False,
                    top_k=3,
                    rag_service=rag_fail,
                )
            )
        assert exc_info.value.status_code == 429
        after_count = asyncio.run(
            mongo_db[CHAT_MESSAGES_COLLECTION].count_documents({"session_id": sid})
        )
        assert after_count == before_count

        # 3. Assistant persistence failure triggers compensating deletion of pending user message
        async def _fail_on_second_insert():
            # Delete fails? No, fail the second insert_one (assistant message)
            orig_insert = mongo_db[CHAT_MESSAGES_COLLECTION].insert_one
            calls = {"n": 0}

            async def _wrapped(doc):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise PyMongoError("simulated assistant write outage")
                return await orig_insert(doc)

            mongo_db[CHAT_MESSAGES_COLLECTION].insert_one = _wrapped
            try:
                with pytest.raises(Exception) as exc_info:
                    await send_session_message(
                        mongo_db=mongo_db,
                        session_id=sid,
                        owner_id="owner-alpha",
                        question="Assistant write fail",
                        document_ids=["f5001111-1111-1111-1111-111111111111"],
                        ask_all=False,
                        top_k=3,
                        rag_service=rag,
                    )
                assert exc_info.value.status_code == 503
            finally:
                mongo_db[CHAT_MESSAGES_COLLECTION].insert_one = orig_insert

        asyncio.run(_fail_on_second_insert())
        assert asyncio.run(
            mongo_db[CHAT_MESSAGES_COLLECTION].count_documents({"session_id": sid})
        ) == before_count

        # 4. Mid-flight session deletion (find_one_and_update returns None) compensates both messages & returns 404
        orig_fau = mongo_db[CHAT_SESSIONS_COLLECTION].find_one_and_update

        async def _simulate_deleted_session(flt, upd, **kwargs):
            return await orig_fau({"_id": "non-existent"}, upd, **kwargs)

        mongo_db[CHAT_SESSIONS_COLLECTION].find_one_and_update = _simulate_deleted_session
        try:
            r_mid_del = client.post(
                f"/api/v1/chat/sessions/{sid}/messages",
                json={
                    "question": "Deleted mid flight",
                    "document_ids": ["f5001111-1111-1111-1111-111111111111"],
                },
            )
            assert r_mid_del.status_code == 404
        finally:
            mongo_db[CHAT_SESSIONS_COLLECTION].find_one_and_update = orig_fau

        assert asyncio.run(
            mongo_db[CHAT_MESSAGES_COLLECTION].count_documents({"session_id": sid})
        ) == before_count

        # 5. Compensation failure logs reconciliation_required without leaking message content
        orig_fau2 = mongo_db[CHAT_SESSIONS_COLLECTION].find_one_and_update

        async def _fail_session_update(flt, upd, **kwargs):
            raise PyMongoError("session update failure")

        mongo_db[CHAT_SESSIONS_COLLECTION].find_one_and_update = _fail_session_update
        mongo_db[CHAT_MESSAGES_COLLECTION].fail_on_delete = PyMongoError("cleanup failure")
        try:
            with caplog.at_level(logging.ERROR):
                r_comp_fail = client.post(
                    f"/api/v1/chat/sessions/{sid}/messages",
                    json={
                        "question": "TOP_SECRET_USER_PROMPT_DO_NOT_LOG",
                        "document_ids": ["f5001111-1111-1111-1111-111111111111"],
                    },
                )
                assert r_comp_fail.status_code == 503
        finally:
            mongo_db[CHAT_SESSIONS_COLLECTION].find_one_and_update = orig_fau2
        assert "reconciliation_required" in caplog.text
        assert "TOP_SECRET_USER_PROMPT_DO_NOT_LOG" not in caplog.text

        # 6. Cross-user isolation: owner-beta cannot access owner-alpha's session or documents
        owner_ref["owner_id"] = "owner-beta"
        assert client.get(f"/api/v1/chat/sessions/{sid}").status_code == 404
        assert client.patch(f"/api/v1/chat/sessions/{sid}", json={"title": "X"}).status_code == 404
        assert client.delete(f"/api/v1/chat/sessions/{sid}").status_code == 404
        assert client.post(
            f"/api/v1/chat/sessions/{sid}/messages",
            json={"question": "Steal", "ask_all": True},
        ).status_code == 404

        # 7. MongoDB unavailable during chat endpoints -> 503
        mongo_db[CHAT_SESSIONS_COLLECTION].always_fail_with = PyMongoError("atlas down")
        try:
            assert client.get("/api/v1/chat/sessions").status_code == 503
        finally:
            mongo_db[CHAT_SESSIONS_COLLECTION].always_fail_with = None


def test_live_atlas_m5_rag_and_chat_if_configured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live MongoDB Atlas M5 integration test gated on TEST_MONGODB_URI; uses disposable DB."""
    test_uri = os.environ.get("TEST_MONGODB_URI", "").strip()
    if not test_uri:
        pytest.skip("TEST_MONGODB_URI is not set; skipping live MongoDB Atlas M5 test.")

    upload_dir = tmp_path / "atlas_m5_uploads"
    faiss_dir = tmp_path / "atlas_m5_faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")

    disposable_db_name = f"documind_m5_test_{uuid4().hex[:12]}"
    assert disposable_db_name != settings.MONGODB_DB_NAME

    async def _run() -> None:
        client = AsyncMongoClient(
            test_uri,
            connectTimeoutMS=settings.MONGODB_CONNECT_TIMEOUT_MS,
            serverSelectionTimeoutMS=settings.MONGODB_SERVER_SELECTION_TIMEOUT_MS,
        )
        try:
            atlas_db = client[disposable_db_name]
            await ensure_indexes(atlas_db)

            embedder = EmbeddingService(
                model_name="gemini-embedding-001",
                document_client=M5DeterministicEmbedder(),
                query_client=M5DeterministicEmbedder(),
            )
            doc_id = str(uuid4())
            chunk_ids = await _seed_mongo_doc_and_index(
                atlas_db,
                upload_dir,
                owner_id="atlas-owner-1",
                doc_id=doc_id,
                filename="atlas_rag.pdf",
                pages=[(3, "Neural retrieval using FAISS and MongoDB Atlas is fast.")],
                embedder=embedder,
            )

            rag = RagService(
                chat_model_name="gemini-3.6-flash",
                similarity_threshold=0.1,
                embedding_service=embedder,
                chat_client=M5MockChatClient(
                    response_factory=lambda _m: {
                        "answer": "FAISS and MongoDB Atlas power fast neural retrieval.",
                        "cited_chunk_ids": chunk_ids[:1],
                        "insufficient_context": False,
                    }
                ),
            )

            app = create_application()
            app.dependency_overrides[get_mongo_database] = lambda: atlas_db
            app.dependency_overrides[get_current_owner_id] = lambda: "atlas-owner-1"
            app.dependency_overrides[get_rag_service] = lambda: rag

            from app.services.chat_history_service import (
                create_chat_session,
                delete_chat_session,
                get_chat_session_detail,
                list_chat_sessions,
                rename_chat_session,
                send_session_message,
            )

            sess = await create_chat_session(atlas_db, owner_id="atlas-owner-1")
            msg_resp = await send_session_message(
                mongo_db=atlas_db,
                session_id=sess.id,
                owner_id="atlas-owner-1",
                question="How does MongoDB and FAISS neural retrieval work?",
                document_ids=[doc_id],
                ask_all=False,
                top_k=3,
                rag_service=rag,
            )
            assert msg_resp.assistant_message.citations[0].page_number == 3

            sessions, total = await list_chat_sessions(atlas_db, owner_id="atlas-owner-1")
            assert total == 1
            assert sessions[0].id == sess.id

            await rename_chat_session(atlas_db, sess.id, "atlas-owner-1", "Atlas Study")
            detail = await get_chat_session_detail(atlas_db, sess.id, "atlas-owner-1")
            assert detail.session.title == "Atlas Study"
            assert detail.total_messages == 2

            # Direct RAG ask-all check against Atlas
            rag_res = await rag.answer_question(
                mongo_db=atlas_db,
                question="Explain FAISS and MongoDB Atlas",
                owner_id="atlas-owner-1",
                ask_all=True,
                top_k=3,
            )
            assert rag_res.insufficient_context is False
            assert rag_res.citations[0].document_id == doc_id

            # Owner isolation on Atlas
            sessions_other, total_other = await list_chat_sessions(atlas_db, owner_id="atlas-owner-2")
            assert total_other == 0
            assert sessions_other == []

            await delete_chat_session(atlas_db, sess.id, "atlas-owner-1")
            assert await atlas_db[CHAT_MESSAGES_COLLECTION].count_documents({"session_id": sess.id}) == 0
        finally:
            await client.drop_database(disposable_db_name)
            await client.close()

    asyncio.run(_run())
