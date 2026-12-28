"""Phase 3 backend tests for chat timeout coordination, error classification, FAISS mismatches, and diagnostics."""

import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import status
from fastapi.testclient import TestClient
import httpx
from google.genai.errors import APIError
from langchain_core.messages import AIMessage
from langchain_google_genai._common import GoogleGenerativeAIError
import pytest

from app.api.v1.endpoints.chat import get_rag_service
from app.core.config import settings
from app.core.dependencies import get_current_owner_id
from app.core.exceptions import AppException
from app.database.indexes import (
    CHAT_MESSAGES_COLLECTION,
    CHAT_SESSIONS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.chat_history_service import create_chat_session
from app.services.embedding_service import (
    EmbeddingService,
    GoogleDirectedRetryWait,
    SharedEmbeddingRateLimiter,
    clear_query_embedding_cache,
)
from app.services.indexing_service import index_document
from app.services.rag_service import RagService
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_google_client_error(
    status_code: int,
    payload: dict,
    headers: dict[str, str] | None = None,
) -> APIError:
    req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/test")
    resp = httpx.Response(status_code=status_code, headers=headers or {}, json=payload, request=req)
    try:
        APIError.raise_for_response(resp)
    except APIError as exc:
        return exc
    raise AssertionError("Expected APIError")


class _FixedEmbedderClient:
    def __init__(self, dim: int = 4, exc: Exception | None = None) -> None:
        self.dim = dim
        self.exc = exc
        self.query_calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.exc:
            raise self.exc
        base = [0.0] * self.dim
        base[0] = 1.0
        return [list(base) for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        self.query_calls += 1
        if self.exc:
            raise self.exc
        base = [0.0] * self.dim
        base[0] = 1.0
        return base


def _seed_indexed_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    tmp_path: Path,
    owner_id: str = "user-chat-1",
    dim: int = 4,
    model_name: str = "gemini-embedding-001",
) -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%test")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "architecture.pdf",
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 128,
                "page_count": 1,
                "extracted_char_count": 64,
                "processing_status": "processed",
                "embedding_status": "pending",
                "embedding_model": None,
                "chunk_count": 0,
                "error_message": None,
                "created_at": now,
                "updated_at": now,
            }
        )
    )
    asyncio.run(
        mongo_db[DOCUMENT_PAGES_COLLECTION].insert_one(
            {
                "_id": str(uuid4()),
                "document_id": doc_id,
                "owner_id": owner_id,
                "page_number": 1,
                "content": "FAISS vector search retrieves grounded evidence for Gemini RAG.",
                "char_count": 64,
            }
        )
    )
    embedder = EmbeddingService(
        model_name=model_name,
        document_client=_FixedEmbedderClient(dim=dim),
        query_client=_FixedEmbedderClient(dim=dim),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    asyncio.run(index_document(mongo_db, doc_id, owner_id=owner_id, embedding_service=embedder))
    return doc_id


@pytest.fixture(autouse=True)
def _isolated_storage_and_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_query_embedding_cache()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    yield
    clear_query_embedding_cache()


def test_query_embedding_success_and_ttl_cache_avoids_duplicate_calls() -> None:
    """1. Successful query embedding returns vector and hits TTL cache on identical repeats."""
    client = _FixedEmbedderClient(dim=4)
    svc = EmbeddingService(
        model_name="gemini-embedding-001",
        query_client=client,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    v1 = svc.embed_query("  What is   FAISS? ")
    v2 = svc.embed_query("What is FAISS?")
    assert v1 == [1.0, 0.0, 0.0, 0.0]
    assert v2 == v1
    assert client.query_calls == 1


def test_query_embedding_429_respects_google_retry_within_budget_or_fails_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2 & 3. Query embedding honors RetryInfo when deadline allows, and fails fast if > budget."""
    waits: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: waits.append(float(s)))

    g_err = _make_google_client_error(
        429,
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "47s"}],
            }
        },
    )
    wrapped = GoogleGenerativeAIError("429 quota")
    wrapped.__cause__ = g_err

    # A) Deadline allows (e.g. +90s) -> Google-directed 47s delay is honored cleanly
    class FlakyOnceQuery:
        def __init__(self) -> None:
            self.calls = 0

        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, _text: str) -> list[float]:
            self.calls += 1
            if self.calls == 1:
                raise wrapped
            return [1.0, 0.0, 0.0, 0.0]

    import time

    svc = EmbeddingService(
        query_client=FlakyOnceQuery(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
        retry_wait=GoogleDirectedRetryWait(max_wait_seconds=60.0),
    )
    vec = svc.embed_query("retry within budget", deadline_at=time.monotonic() + 90.0, use_cache=False)
    assert vec == [1.0, 0.0, 0.0, 0.0]
    assert waits == [47.0]

    # B) Tight RAG deadline (+25s < 47s retryDelay) -> fails fast without sleeping 47s!
    waits.clear()

    class Always429Query:
        def __init__(self) -> None:
            self.calls = 0

        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, _text: str) -> list[float]:
            self.calls += 1
            raise wrapped

    always_429 = Always429Query()
    svc_fast_fail = EmbeddingService(
        query_client=always_429,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    with pytest.raises(AppException) as exc_info:
        svc_fast_fail.embed_query("fast fail over budget", deadline_at=time.monotonic() + 25.0, use_cache=False)
    assert exc_info.value.status_code == 429
    assert exc_info.value.code == "embedding_rate_limited"
    assert always_429.calls == 1
    assert waits == []


def test_embedding_retry_exhaustion_returns_429(monkeypatch: pytest.MonkeyPatch) -> None:
    """4. Embedding retry exhaustion raises HTTP 429 AppException cleanly."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    monkeypatch.setattr(settings, "EMBEDDING_MAX_RETRY_ATTEMPTS", 4)

    class ExhaustedQuery:
        def __init__(self) -> None:
            self.calls = 0

        def embed_documents(self, texts):
            return []

        def embed_query(self, _text: str) -> list[float]:
            self.calls += 1
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    q = ExhaustedQuery()
    svc = EmbeddingService(
        query_client=q,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    with pytest.raises(AppException) as exc_info:
        svc.embed_query("exhaust retries", use_cache=False)
    assert q.calls == 4
    assert exc_info.value.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert exc_info.value.code == "embedding_rate_limited"


def test_gemini_chat_timeout_rate_limit_auth_and_nested_classification(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """5, 6, 7 & 8. Distinguishes 504 timeouts, 429 limits, 503 auth, nested errors & logs correlation ID."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_indexed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        query_client=_FixedEmbedderClient(dim=4),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    # Test 5: Timeout (httpx.ReadTimeout) when deadline is tight stops quickly -> 504 chat_timeout
    class TimeoutChat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise httpx.ReadTimeout("upstream read timed out")

    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 15.0)
    timeout_chat = TimeoutChat()
    rag_timeout = RagService(
        chat_model_name="gemini-3.8-flash",
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=timeout_chat,
    )
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_t:
            asyncio.run(
                rag_timeout.answer_question(
                    mongo_db=mongo_db,
                    question="Why did chat time out?",
                    owner_id="user-chat-1",
                    document_ids=[doc_id],
                )
            )
    assert exc_t.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_t.value.code == "chat_timeout"
    assert timeout_chat.calls == 1
    assert "stage=gemini_chat" in caplog.text
    assert "Why did chat time out?" not in caplog.text

    # Test 6 & 8: Nested wrapper wrapping ClientError(429) WITHOUT '429' in outer str() -> 429 chat_rate_limited
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 60.0)
    nested_429 = GoogleGenerativeAIError("Provider rejected request")
    nested_429.__cause__ = _make_google_client_error(
        429,
        {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "RPM hit"}},
    )

    class Nested429Chat:
        def invoke(self, _msgs):
            raise nested_429

    rag_nested_429 = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=Nested429Chat(),
    )
    with pytest.raises(AppException) as exc_429:
        asyncio.run(
            rag_nested_429.answer_question(
                mongo_db=mongo_db,
                question="Nested 429 check",
                owner_id="user-chat-1",
                document_ids=[doc_id],
            )
        )
    assert exc_429.value.status_code == 429
    assert exc_429.value.code == "chat_rate_limited"

    # Test 7 & 8: Nested ClientError(403) WITHOUT '403' in outer str() -> 503 chat_auth_failed
    nested_403 = GoogleGenerativeAIError("Caller failure secret=AIzaSyNeverLogMe")
    nested_403.__cause__ = _make_google_client_error(
        403,
        {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "Key invalid AIzaSyNeverLogMe"}},
    )

    class NestedAuthChat:
        def invoke(self, _msgs):
            raise nested_403

    rag_auth = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=NestedAuthChat(),
    )
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_auth:
            asyncio.run(
                rag_auth.answer_question(
                    mongo_db=mongo_db,
                    question="Nested auth check",
                    owner_id="user-chat-1",
                    document_ids=[doc_id],
                )
            )
    assert exc_auth.value.status_code == 503
    assert exc_auth.value.code == "chat_auth_failed"
    assert "AIzaSyNeverLogMe" not in caplog.text


def test_faiss_model_and_dimension_mismatch_return_409_and_log_stage(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """9 & 10. FAISS model mismatch and dimension mismatch return 409 and log stage=faiss_retrieval."""
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_indexed_doc(mongo_db, tmp_path, dim=4, model_name="gemini-embedding-001")

    # 9) Model mismatch
    wrong_model_embedder = EmbeddingService(
        model_name="other-embedding-model",
        query_client=_FixedEmbedderClient(dim=4),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    rag_model_mismatch = RagService(embedding_service=wrong_model_embedder)
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_mm:
            asyncio.run(
                rag_model_mismatch.answer_question(
                    mongo_db=mongo_db,
                    question="Model mismatch test",
                    owner_id="user-chat-1",
                    document_ids=[doc_id],
                )
            )
    assert exc_mm.value.status_code == status.HTTP_409_CONFLICT
    assert exc_mm.value.code == "embedding_model_mismatch"
    assert "stage=faiss_retrieval" in caplog.text

    # 10) Dimension mismatch
    wrong_dim_embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        query_client=_FixedEmbedderClient(dim=8),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    rag_dim_mismatch = RagService(embedding_service=wrong_dim_embedder)
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_dm:
            asyncio.run(
                rag_dim_mismatch.answer_question(
                    mongo_db=mongo_db,
                    question="Dimension mismatch test",
                    owner_id="user-chat-1",
                    document_ids=[doc_id],
                )
            )
    assert exc_dm.value.status_code == status.HTTP_409_CONFLICT
    assert exc_dm.value.code == "embedding_dimension_mismatch"
    assert "stage=faiss_retrieval" in caplog.text


def test_chat_history_compensation_and_success_persistence_with_correlation_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """11 & 12. Chat history rolls back user msg on failure, persists full turn on success, echoes X-Request-ID."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 15.0)
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_indexed_doc(mongo_db, tmp_path, dim=4)
    session = asyncio.run(create_chat_session(mongo_db=mongo_db, owner_id="user-chat-1"))
    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        query_client=_FixedEmbedderClient(dim=4),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    # 11) Failure during RAG (504 timeout) compensates user message insert cleanly
    class TimeoutChat:
        def invoke(self, _msgs):
            raise httpx.ReadTimeout("timeout during chat")

    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: mongo_db
    app.dependency_overrides[get_current_owner_id] = lambda: "user-chat-1"
    app.dependency_overrides[get_rag_service] = lambda: RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=TimeoutChat(),
    )
    try:
        with TestClient(app) as client:
            resp_fail = client.post(
                f"/api/v1/chat/sessions/{session.id}/messages",
                headers={"X-Request-ID": "req-timeout-001"},
                json={"question": "Does FAISS timeout compensate?", "document_ids": [doc_id]},
            )
        assert resp_fail.status_code == 504
        assert resp_fail.headers.get("X-Request-ID") == "req-timeout-001"
        assert resp_fail.json()["error"]["code"] == "chat_timeout"
        assert len(mongo_db[CHAT_MESSAGES_COLLECTION].docs) == 0

        # 12) Success persists user + assistant messages and updates session metadata
        class OkChat:
            def invoke(self, _msgs):
                return AIMessage(
                    content='{"answer": "FAISS vector search grounds answers.", "cited_chunk_ids": [1], "insufficient_context": false}'
                )

        app.dependency_overrides[get_rag_service] = lambda: RagService(
            similarity_threshold=0.1,
            embedding_service=embedder,
            chat_client=OkChat(),
        )
        with TestClient(app) as client:
            resp_ok = client.post(
                f"/api/v1/chat/sessions/{session.id}/messages",
                headers={"X-Request-ID": "req-success-002"},
                json={"question": "What does FAISS do?", "document_ids": [doc_id]},
            )
        assert resp_ok.status_code == 200
        assert resp_ok.headers.get("X-Request-ID") == "req-success-002"
        payload = resp_ok.json()
        assert "FAISS vector search" in payload["answer"]
        assert payload["session"]["message_count"] == 2
        assert len(mongo_db[CHAT_MESSAGES_COLLECTION].docs) == 2
        saved_session = asyncio.run(
            mongo_db[CHAT_SESSIONS_COLLECTION].find_one({"_id": session.id})
        )
        assert saved_session is not None
        assert saved_session["message_count"] == 2
    finally:
        app.dependency_overrides.clear()
