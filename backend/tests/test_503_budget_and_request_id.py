"""Offline deterministic tests for 503 retry budget protection and x-goog-request-id logging."""

import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import status
from google.genai.errors import APIError
import httpx
from langchain_core.messages import AIMessage
from langchain_google_genai.chat_models import _handle_server_error
import pytest

from app.core.config import settings
from app.core.exceptions import AppException
from app.database.indexes import DOCUMENT_PAGES_COLLECTION, DOCUMENTS_COLLECTION
from app.services.embedding_service import (
    EmbeddingService,
    SharedEmbeddingRateLimiter,
    clear_query_embedding_cache,
    extract_safe_embedding_diagnostics,
)
from app.services.indexing_service import index_document
from app.services.rag_service import RagService
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_upstream_error(
    status_code: int,
    rpc_status: str,
    headers: dict[str, str] | None = None,
    message: str = "Upstream temporary failure",
) -> Exception:
    req = httpx.Request(
        "POST",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
        headers={
            "x-goog-api-key": "FAKE-API-KEY-SECRET-999",
            "authorization": "Bearer FAKE-BEARER-SECRET-888",
        },
    )
    resp = httpx.Response(
        status_code,
        headers=headers or {},
        json={"error": {"code": status_code, "message": message, "status": rpc_status}},
        request=req,
    )
    try:
        APIError.raise_for_response(resp)
    except APIError as sdk_err:
        try:
            _handle_server_error(sdk_err)  # type: ignore[arg-type]
        except Exception as lc_err:
            return lc_err
    raise AssertionError("Expected APIError")


class _FixedEmbedder:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]


def _seed_doc(mongo_db: InMemoryAsyncMongoDatabase, tmp_path: Path, owner_id: str = "u-503-budget") -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%503budget")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "budget_spec.pdf",
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 256,
                "page_count": 1,
                "extracted_char_count": 72,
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
                "content": "CONFIDENTIAL_DOC_BODY_TOKEN fast 503 retry budget protection.",
                "char_count": 72,
            }
        )
    )
    embedder = EmbeddingService(
        document_client=_FixedEmbedder(),
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    asyncio.run(index_document(mongo_db, doc_id, owner_id=owner_id, embedding_service=embedder))
    return doc_id


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_query_embedding_cache()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    yield
    clear_query_embedding_cache()


def test_1_fast_503_retries_and_succeeds_with_ample_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1. Fast 503 (<18s) with sufficient remaining deadline retries and succeeds."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))
    import app.services.rag_service as rag_mod

    clock = {"t": 100.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    fast_503 = _make_upstream_error(
        503,
        "UNAVAILABLE",
        headers={"X-Goog-Request-Id": "goog-fast-503-id"},
    )

    class FastFlaky503:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            if self.calls == 1:
                clock["t"] += 2.0  # Fast < 18s; ~68s remains
                raise fast_503
            clock["t"] += 1.5
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Recovered after fast 503.",
                        "cited_chunk_ids": [1],
                        "insufficient_context": False,
                    }
                )
            )

    client = FastFlaky503()
    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=client)
    with caplog.at_level(logging.INFO):
        res = asyncio.run(
            rag.answer_question(
                mongo_db=mongo_db,
                question="Fast 503 retry check?",
                owner_id="u-503-budget",
                document_ids=[doc_id],
            )
        )
    assert client.calls == 2
    assert len(sleeps) == 1
    assert "Recovered after fast 503." in res.answer
    assert "goog_request_id=goog-fast-503-id" in caplog.text
    assert "retry_decision=retry" in caplog.text


def test_2_slow_503_fails_fast_without_cascading_into_504(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """2. Slow 503 (~34s) fails fast after 1 attempt with chat_upstream_unavailable instead of retrying into 504."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))
    import app.services.rag_service as rag_mod

    clock = {"t": 200.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    slow_503 = _make_upstream_error(
        503,
        "UNAVAILABLE",
        headers={"x-goog-request-id": "goog-slow-503-abc"},
    )

    class Slow34s503:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 34.0  # Mirrors production ~34s 503 attempt
            raise slow_503

    client = Slow34s503()
    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=client)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="Slow 503 fail fast?",
                    owner_id="u-503-budget",
                    document_ids=[doc_id],
                )
            )

    assert client.calls == 1
    assert sleeps == []
    assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_info.value.code == "chat_upstream_unavailable"
    assert "retry_decision=stop_slow_unavailable" in caplog.text
    assert "goog_request_id=goog-slow-503-abc" in caplog.text
    assert "error_category=upstream_unavailable" in caplog.text


def test_3_insufficient_remaining_deadline_after_backoff_stops_503_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """3. Fast 503 stops cleanly when remaining deadline minus backoff cannot fit a meaningful retry."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))
    import app.services.rag_service as rag_mod

    clock = {"t": 300.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    # Tight effective remaining budget where wait + 20s unavailable call budget exceeds remaining
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 25.0)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    fast_503 = _make_upstream_error(503, "UNAVAILABLE")

    class TightBudget503:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 8.0  # Fast <18s, leaving 17s < 20s unavailable budget + wait
            raise fast_503

    client = TightBudget503()
    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=client)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="Insufficient budget after 503?",
                    owner_id="u-503-budget",
                    document_ids=[doc_id],
                )
            )

    assert client.calls == 1
    assert sleeps == []
    assert exc_info.value.status_code == 503
    assert exc_info.value.code == "chat_upstream_unavailable"
    assert "retry_decision=stop_deadline_budget" in caplog.text


def test_4_request_id_extraction_present_missing_and_sanitized_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """4. x-goog-request-id extracts safely when present/missing and never logs secrets or doc text."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)

    present_err = _make_upstream_error(
        503,
        "UNAVAILABLE",
        headers={
            "x-goog-request-id": "req-98765_xyz",
            "x-goog-api-key": "SHOULD_NEVER_APPEAR_KEY",
            "authorization": "Bearer SHOULD_NEVER_APPEAR_TOKEN",
            "set-cookie": "session=NEVER_LOG_COOKIE",
        },
        message="High demand key=SHOULD_NEVER_APPEAR_KEY",
    )
    diag_present = extract_safe_embedding_diagnostics(present_err)
    assert diag_present["goog_request_id"] == "req-98765_xyz"

    missing_err = _make_upstream_error(503, "UNAVAILABLE", headers={})
    diag_missing = extract_safe_embedding_diagnostics(missing_err)
    assert diag_missing["goog_request_id"] is None

    # Verify logging with missing request ID emits goog_request_id=none and redacts all secrets/prompts
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class Always503NoHeader:
        def invoke(self, _msgs):
            raise missing_err

    rag = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=Always503NoHeader(),
    )
    with caplog.at_level(logging.INFO):
        with pytest.raises(AppException):
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="SENSITIVE_USER_PROMPT_SECRET",
                    owner_id="u-503-budget",
                    document_ids=[doc_id],
                )
            )
    assert "goog_request_id=none" in caplog.text
    assert "FAKE-API-KEY-SECRET-999" not in caplog.text
    assert "FAKE-BEARER-SECRET-888" not in caplog.text
    assert "SENSITIVE_USER_PROMPT_SECRET" not in caplog.text
    assert "CONFIDENTIAL_DOC_BODY_TOKEN" not in caplog.text


def test_5_504_classification_with_request_id_remains_intact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """5. Existing 504 DEADLINE_EXCEEDED classification remains intact and logs goog_request_id safely."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.rag_service as rag_mod

    clock = {"t": 400.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_504 = _make_upstream_error(
        504,
        "DEADLINE_EXCEEDED",
        headers={"x-goog-request-id": "goog-504-trace-1"},
    )

    class Slow504:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 29.8
            raise err_504

    client = Slow504()
    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=client)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_504:
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="Verify 504 classification?",
                    owner_id="u-503-budget",
                    document_ids=[doc_id],
                )
            )

    assert client.calls == 2  # At most 1 bounded 504 retry before stopping
    assert exc_504.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_504.value.code == "chat_timeout"
    assert "error_category=upstream_deadline_exceeded" in caplog.text
    assert "goog_request_id=goog-504-trace-1" in caplog.text
