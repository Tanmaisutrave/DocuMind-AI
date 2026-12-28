"""Deterministic offline tests covering all 10 bounded 504 recovery requirements."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import inspect
import json
import logging
from pathlib import Path
import re
import threading
from uuid import uuid4

from fastapi import status
from fastapi.testclient import TestClient
from google.genai.errors import APIError
import httpx
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from langchain_google_genai._common import GoogleGenerativeAIError
from langchain_google_genai.chat_models import _handle_server_error
import pytest
from tenacity import RetryCallState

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
from app.services.intelligence_utils import invoke_gemini_json
from app.services.rag_service import (
    RagService,
    _is_eligible_upstream_504,
    _map_chat_error_and_diag,
    run_gemini_call_with_retry,
)
from app.services.summary_service import clear_summary_map_checkpoints, summarize_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_upstream_error(
    status_code: int,
    rpc_status: str,
    headers: dict[str, str] | None = None,
) -> Exception:
    req = httpx.Request(
        "POST",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
    )
    resp = httpx.Response(
        status_code,
        headers=headers or {},
        json={"error": {"code": status_code, "message": "upstream", "status": rpc_status}},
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


def _seed_doc(mongo_db: InMemoryAsyncMongoDatabase, tmp_path: Path, owner_id: str = "u-504-rec") -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%504rec")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "recovery_spec.pdf",
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 256,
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
                "content": "Gemini 504 bounded recovery retries at most once inside deadline.",
                "char_count": 64,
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
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    yield
    clear_query_embedding_cache()


def test_1_and_4_slow_504_with_28s_remaining_retries_once_caps_timeout_and_succeeds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1 & 4. Production scenario (~38.7s 504 leaving ~28.5s) runs 1 bounded retry with capped SDK timeout and succeeds."""
    import app.services.rag_service as rag_mod

    clock = {"t": 100.0}

    def sim_sleep(secs: float) -> None:
        clock["t"] += float(secs)

    monkeypatch.setattr("tenacity.nap.time.sleep", sim_sleep)
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 70.0)
    monkeypatch.setattr(settings, "GEMINI_CHAT_TIMEOUT_SECONDS", 40.0)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    observed_requests: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        call_num = len(observed_requests) + 1
        observed_requests.append(
            {
                "x_server_timeout": req.headers.get("x-server-timeout"),
                "read_timeout": req.extensions.get("timeout", {}).get("read"),
            }
        )
        if call_num == 1:
            clock["t"] += 38.735
            return httpx.Response(
                504,
                headers={"x-goog-request-id": "req-504-attempt-1"},
                json={"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "deadline"}},
                request=req,
            )
        clock["t"] += 6.0
        payload = json.dumps(
            {
                "answer": "Recovered on bounded second attempt.",
                "cited_chunk_ids": [1],
                "insufficient_context": False,
            }
        )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": payload}], "role": "model"},
                        "finishReason": "STOP",
                    }
                ]
            },
            request=req,
        )

    sdk_client = ChatGoogleGenerativeAI(
        model="gemini-3.8-flash",
        api_key="fixture-nonreal-gemini-token-012345",
        max_tokens=2048,
        max_retries=0,
        request_timeout=40.0,
        client_args={"timeout": 40.0, "transport": httpx.MockTransport(handler)},
        response_mime_type="application/json",
    )

    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=sdk_client)
    with caplog.at_level(logging.INFO):
        res = asyncio.run(
            rag.answer_question(
                mongo_db=mongo_db,
                question="Recover from single slow 504?",
                owner_id="u-504-rec",
                document_ids=[doc_id],
            )
        )

    assert len(observed_requests) == 2
    # Attempt 1 used 40.0s; Attempt 2 was dynamically capped below remaining (~28s-30s) rather than 40.0s!
    assert observed_requests[0]["read_timeout"] == 40.0
    assert observed_requests[1]["read_timeout"] < 31.0
    assert int(observed_requests[1]["x_server_timeout"]) <= 31
    assert "Recovered on bounded second attempt." in res.answer
    assert "retry_decision=retry" in caplog.text
    assert "final_outcome=succeeded" in caplog.text


def test_2_and_7_and_8_repeated_504_stops_after_one_additional_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """2, 7 & 8. 504 followed by another 504 executes at most 1 retry (2 calls total) and returns 504 chat_timeout."""
    import app.services.rag_service as rag_mod

    clock = {"t": 200.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 120.0)
    monkeypatch.setattr(settings, "GEMINI_CHAT_MAX_RETRY_ATTEMPTS", 4)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_504 = _make_upstream_error(504, "DEADLINE_EXCEEDED", headers={"x-goog-request-id": "req-504-loop-guard"})

    class Always504Client:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 20.0
            raise err_504

    c = Always504Client()
    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=c)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="Bounded 504 retry cap?",
                    owner_id="u-504-rec",
                    document_ids=[doc_id],
                )
            )

    # Even with 80s remaining and max_attempts=4, no more than 1 additional 504 retry (2 total)
    assert c.calls == 2
    assert exc_info.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_info.value.code == "chat_timeout"
    assert "retry_decision=stop_504_retry_limit" in caplog.text
    assert "goog_request_id=req-504-loop-guard" in caplog.text


def test_3_504_with_insufficient_remaining_budget_does_not_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """3. When remaining deadline cannot fit wait + min 15s attempt + reserve, 504 stops at Attempt 1."""
    sleeps: list[float] = []
    import app.services.rag_service as rag_mod

    clock = {"t": 300.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 52.0)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_504 = _make_upstream_error(504, "DEADLINE_EXCEEDED")

    class SlowTight504:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 38.0  # Only 14.0s left (< 15s + reserve + wait)
            raise err_504

    sc = SlowTight504()
    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=sc)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="Insufficient budget on 504?",
                    owner_id="u-504-rec",
                    document_ids=[doc_id],
                )
            )

    assert sc.calls == 1
    assert sleeps == []
    assert exc_info.value.code == "chat_timeout"
    assert "retry_decision=stop_deadline_budget" in caplog.text


def test_5_and_6_slow_503_stops_fast_503_recovers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """5 & 6. Slow 503 fails fast at 1 attempt while fast 503 recovers cleanly within budget."""
    import app.services.rag_service as rag_mod

    clock = {"t": 400.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_503 = _make_upstream_error(503, "UNAVAILABLE")

    class Slow503:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 25.0  # >= 18s slow 503 cutoff
            raise err_503

    slow = Slow503()
    with pytest.raises(AppException) as exc_503:
        asyncio.run(
            RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=slow).answer_question(
                mongo_db=mongo_db,
                question="Slow 503 still fails fast?",
                owner_id="u-504-rec",
                document_ids=[doc_id],
            )
        )
    assert slow.calls == 1
    assert exc_503.value.code == "chat_upstream_unavailable"

    class FastFlaky503:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 2.0
            if self.calls == 1:
                raise err_503
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Fast 503 recovered.",
                        "cited_chunk_ids": [1],
                        "insufficient_context": False,
                    }
                )
            )

    fast = FastFlaky503()
    res = asyncio.run(
        RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=fast).answer_question(
            mongo_db=mongo_db,
            question="Fast 503 retries?",
            owner_id="u-504-rec",
            document_ids=[doc_id],
        )
    )
    assert fast.calls == 2
    assert "Fast 503 recovered." in res.answer


def test_9_session_endpoint_504_failure_persists_no_partial_or_duplicate_messages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """9. Failed bounded 504 turn leaves zero partial/duplicate messages in DB; manual retry then persists exactly 2."""
    import app.services.rag_service as rag_mod

    clock = {"t": 500.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-504-session")
    session = asyncio.run(create_chat_session(mongo_db=mongo_db, owner_id="u-504-session"))
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_504 = _make_upstream_error(504, "DEADLINE_EXCEEDED")

    class Exhaust504:
        def invoke(self, _msgs):
            clock["t"] += 20.0
            raise err_504

    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: mongo_db
    app.dependency_overrides[get_current_owner_id] = lambda: "u-504-session"
    app.dependency_overrides[get_rag_service] = lambda: RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=Exhaust504(),
    )
    try:
        with TestClient(app) as client:
            fail_resp = client.post(
                f"/api/v1/chat/sessions/{session.id}/messages",
                json={"question": "First failed attempt?", "document_ids": [doc_id]},
            )
            assert fail_resp.status_code == 504
            assert fail_resp.json()["error"]["code"] == "chat_timeout"
            assert len(mongo_db[CHAT_MESSAGES_COLLECTION].docs) == 0

            class SucceededRetry:
                def invoke(self, _msgs):
                    return AIMessage(
                        content=json.dumps(
                            {
                                "answer": "Manual retry answer persisted cleanly.",
                                "cited_chunk_ids": [1],
                                "insufficient_context": False,
                            }
                        )
                    )

            app.dependency_overrides[get_rag_service] = lambda: RagService(
                similarity_threshold=0.1,
                embedding_service=embedder,
                chat_client=SucceededRetry(),
            )
            ok_resp = client.post(
                f"/api/v1/chat/sessions/{session.id}/messages",
                json={"question": "First failed attempt?", "document_ids": [doc_id]},
            )
            assert ok_resp.status_code == 200
            assert len(mongo_db[CHAT_MESSAGES_COLLECTION].docs) == 2
            saved_session = asyncio.run(
                mongo_db[CHAT_SESSIONS_COLLECTION].find_one({"_id": session.id})
            )
            assert saved_session is not None
            assert saved_session["message_count"] == 2
    finally:
        app.dependency_overrides.clear()


def test_a_http_502_with_deadline_exceeded_408_and_incomplete_diag_never_enter_504_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test A: HTTP 502 + DEADLINE_EXCEEDED stays 502 chat_upstream_bad_gateway; HTTP 408 & incomplete diag stay ineligible."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.rag_service as rag_mod

    clock = {"t": 600.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 70.0)

    # 1) HTTP 502 carrying rpc_status=DEADLINE_EXCEEDED
    err_502 = _make_upstream_error(502, "DEADLINE_EXCEEDED")
    mapped_502, diag_502 = _map_chat_error_and_diag(err_502)
    assert mapped_502.status_code == status.HTTP_502_BAD_GATEWAY
    assert mapped_502.code == "chat_upstream_bad_gateway"
    assert diag_502["error_category"] == "upstream_bad_gateway"
    assert _is_eligible_upstream_504(diag_502, err_502) is False

    # 2) HTTP 408 (with or without DEADLINE_EXCEEDED) never qualifies as upstream 504
    for err_408 in (
        _make_upstream_error(408, "DEADLINE_EXCEEDED"),
        _make_upstream_error(408, "REQUEST_TIMEOUT"),
    ):
        mapped_408, diag_408 = _map_chat_error_and_diag(err_408)
        assert diag_408["error_category"] != "upstream_deadline_exceeded"
        assert _is_eligible_upstream_504(diag_408, err_408) is False

    # 3) Incomplete / message-only diagnostics fail safely
    incomplete_err = RuntimeError("Upstream 504 DEADLINE_EXCEEDED without response metadata")
    _, diag_incomplete = _map_chat_error_and_diag(incomplete_err)
    assert diag_incomplete["error_category"] != "upstream_deadline_exceeded"
    assert _is_eligible_upstream_504(diag_incomplete, incomplete_err) is False

    # 4) Verify HTTP 502 + DEADLINE_EXCEEDED never enters bounded 504 recovery inside RagService
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-502-guard")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class Always502Deadline:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 12.0  # >10s slow threshold; would previously hit _StopOnSlowTimeout
            raise err_502

    c502 = Always502Deadline()
    with caplog.at_level(logging.INFO):
        with pytest.raises(AppException) as exc_out:
            asyncio.run(
                RagService(
                    similarity_threshold=0.1,
                    embedding_service=embedder,
                    chat_client=c502,
                ).answer_question(
                    mongo_db=mongo_db,
                    question="Verify 502 DEADLINE_EXCEEDED handling?",
                    owner_id="u-502-guard",
                    document_ids=[doc_id],
                )
            )
    assert exc_out.value.status_code == status.HTTP_502_BAD_GATEWAY
    assert exc_out.value.code == "chat_upstream_bad_gateway"
    assert "stop_504_retry_limit" not in caplog.text
    assert "retry_reason=upstream_deadline_exceeded" not in caplog.text
    assert "retry_reason=upstream_bad_gateway" in caplog.text


def test_b_local_httpx_read_timeout_with_504_stays_client_socket_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test B: Local httpx.ReadTimeout mentioning '504' classifies as client_socket_timeout and skips 504 recovery."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.rag_service as rag_mod

    clock = {"t": 700.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 70.0)

    raw_local = httpx.ReadTimeout("upstream proxy returned 504 while reading socket")
    wrapped_local = GoogleGenerativeAIError("SDK wrapper: 504 read timeout")
    wrapped_local.__cause__ = raw_local

    for err in (raw_local, wrapped_local):
        mapped, diag = _map_chat_error_and_diag(err)
        assert mapped.code == "chat_timeout"
        assert diag["error_category"] == "client_socket_timeout"
        assert _is_eligible_upstream_504(diag, err) is False

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-local-504")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class SlowLocalTimeoutClient:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 20.0
            raise raw_local

    lc = SlowLocalTimeoutClient()
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                RagService(
                    similarity_threshold=0.1,
                    embedding_service=embedder,
                    chat_client=lc,
                ).answer_question(
                    mongo_db=mongo_db,
                    question="Local timeout mentioning 504?",
                    owner_id="u-local-504",
                    document_ids=[doc_id],
                )
            )
    assert lc.calls == 1
    assert exc_info.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_info.value.code == "chat_timeout"
    assert "retry_decision=stop_slow_timeout" in caplog.text
    assert "error_category=client_socket_timeout" in caplog.text


def test_c_local_timeout_with_deadline_exceeded_stays_local_and_ineligible(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test C: Local TimeoutError/ReadTimeout containing 'DEADLINE_EXCEEDED' stays client_socket_timeout."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.rag_service as rag_mod

    clock = {"t": 800.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 70.0)

    local_py_err = TimeoutError("DEADLINE_EXCEEDED on local socket")
    local_httpx_err = httpx.ReadTimeout("DEADLINE_EXCEEDED while awaiting chunk")

    for err in (local_py_err, local_httpx_err):
        mapped, diag = _map_chat_error_and_diag(err)
        assert mapped.code == "chat_timeout"
        assert diag["error_category"] == "client_socket_timeout"
        assert _is_eligible_upstream_504(diag, err) is False

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-local-dl")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class SlowPyTimeoutClient:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 20.0
            raise local_py_err

    pc = SlowPyTimeoutClient()
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                RagService(
                    similarity_threshold=0.1,
                    embedding_service=embedder,
                    chat_client=pc,
                ).answer_question(
                    mongo_db=mongo_db,
                    question="Local DEADLINE_EXCEEDED timeout?",
                    owner_id="u-local-dl",
                    document_ids=[doc_id],
                )
            )
    assert pc.calls == 1
    assert exc_info.value.code == "chat_timeout"
    assert "error_category=client_socket_timeout" in caplog.text


def test_d_deadline_reserve_boundaries_and_unused_param_removal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test D: Response reserve boundaries enforce positive post-reserve window and min_call_timeout_seconds is removed."""
    import app.services.rag_service as rag_mod

    assert "min_call_timeout_seconds" not in inspect.signature(run_gemini_call_with_retry).parameters

    clock = {"t": 100.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    def _run_boundary(remaining: float, reserve: float = 1.0, per_call: float = 40.0) -> tuple[int, list[float | None]]:
        clock["t"] = 100.0
        seen_timeouts: list[float | None] = []

        def _invoke(eff_timeout: float | None):
            seen_timeouts.append(eff_timeout)
            return AIMessage(content="ok")

        run_gemini_call_with_retry(
            invoke_fn=_invoke,
            model_name="gemini-3.8-flash",
            stage="gemini_chat",
            operation="reserve_test",
            max_attempts=3,
            deadline_at=clock["t"] + remaining,
            per_call_timeout_seconds=per_call,
            response_reserve_seconds=reserve,
        )
        return len(seen_timeouts), seen_timeouts

    # 1) Remaining < 1s -> rejects before invoking
    with pytest.raises(TimeoutError):
        _run_boundary(remaining=0.8)

    # 2) Exactly 2.0s remaining -> rejects before invoking
    with pytest.raises(TimeoutError):
        _run_boundary(remaining=2.0)

    # 3) Slightly above 2.0s (2.25s with 1.0s reserve) -> runs with 1.25s timeout
    calls_above_2, timeouts_above_2 = _run_boundary(remaining=2.25, reserve=1.0)
    assert calls_above_2 == 1
    assert timeouts_above_2[0] == pytest.approx(1.25)

    # 4) Customized 5.0s reserve with only 3.0s remaining -> never violates reserve (0 attempts)
    clock["t"] = 100.0
    custom_attempts: list[float | None] = []

    def _never_called(eff_timeout: float | None):
        custom_attempts.append(eff_timeout)
        return AIMessage(content="unexpected")

    with pytest.raises(TimeoutError):
        run_gemini_call_with_retry(
            invoke_fn=_never_called,
            model_name="gemini-3.8-flash",
            stage="gemini_chat",
            operation="reserve_5s_exhausted",
            max_attempts=3,
            deadline_at=103.0,
            per_call_timeout_seconds=40.0,
            response_reserve_seconds=5.0,
        )
    assert custom_attempts == []

    # 5) Valid retry window preserves customized 5.0s reserve across Attempt 1 -> Attempt 2
    clock["t"] = 200.0
    retry_timeouts: list[float | None] = []
    err_503 = _make_upstream_error(503, "UNAVAILABLE")

    def _retry_reserve(eff_timeout: float | None):
        retry_timeouts.append(eff_timeout)
        if len(retry_timeouts) == 1:
            clock["t"] += 2.0  # 33.0s left after attempt 1
            raise err_503
        return AIMessage(content="recovered")

    res = run_gemini_call_with_retry(
        invoke_fn=_retry_reserve,
        model_name="gemini-3.8-flash",
        stage="gemini_chat",
        operation="reserve_5s_retry",
        max_attempts=3,
        deadline_at=235.0,
        per_call_timeout_seconds=40.0,
        response_reserve_seconds=5.0,
    )
    assert res.content == "recovered"
    assert len(retry_timeouts) == 2
    # Attempt 1 had 35.0s left -> capped at 35.0 - 5.0 = 30.0s
    assert retry_timeouts[0] == pytest.approx(30.0)
    # Attempt 2 ran after 2s call + ~1-2s jitter wait (<33s remaining) -> capped at remaining - 5.0s
    remaining_at_attempt_2 = 235.0 - clock["t"]
    assert retry_timeouts[1] <= remaining_at_attempt_2 - 5.0 + 1e-6
    assert retry_timeouts[1] < 30.0


def test_e_summary_and_intelligence_retain_zero_slow_504_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test E: Summary & intelligence_utils keep max_slow_504_retries=0 even with ample remaining deadline."""
    clear_summary_map_checkpoints()
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.intelligence_utils as intel_mod
    import app.services.rag_service as rag_mod
    import app.services.summary_service as sum_mod

    clock = {"t": 900.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(intel_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(sum_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "SUMMARY_REQUEST_DEADLINE_SECONDS", 150.0)
    monkeypatch.setattr(settings, "SUMMARY_MAX_RETRY_ATTEMPTS", 3)

    err_504 = _make_upstream_error(504, "DEADLINE_EXCEEDED")

    class Slow504IntelClient:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 20.0  # 130.0s still left under 150.0s summary deadline
            raise err_504

    # 1) Direct intelligence_utils.invoke_gemini_json stops after 1 attempt on slow 504
    ic = Slow504IntelClient()
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_intel:
            invoke_gemini_json(
                ic,
                "sys",
                "human",
                deadline_at=clock["t"] + 150.0,
                per_call_timeout_seconds=45.0,
                max_attempts=3,
                operation="summary_map",
                stage="summary_map",
                model_name="gemini-3.8-flash",
            )
    assert ic.calls == 1
    assert exc_intel.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert "retry_decision=stop_slow_timeout" in caplog.text

    # 2) End-to-end summary_service.summarize_document also executes strictly 1 attempt
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-summary-iso")
    sc = Slow504IntelClient()
    clock["t"] = 1200.0
    with pytest.raises(AppException) as exc_sum:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="u-summary-iso",
                chat_client=sc,
            )
        )
    assert sc.calls == 1
    assert exc_sum.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_sum.value.code == "chat_timeout"


def test_504_3_a_retry_jitter_consistency_across_stop_log_and_sleep(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """504.3-A: Stop checks, logged delay_seconds, and actual sleep match identically per attempt; Retry-After intact."""
    import app.services.rag_service as rag_mod

    clock = {"t": 100.0}
    actual_sleeps: list[float] = []

    def sim_sleep(secs: float) -> None:
        actual_sleeps.append(float(secs))
        clock["t"] += float(secs)

    monkeypatch.setattr("tenacity.nap.time.sleep", sim_sleep)
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    # Spy on GoogleDirectedRetryWait to verify every stop check and wait callback resolves identical delay per attempt
    observed_by_attempt: dict[int, list[float]] = {}
    orig_resolve = GoogleDirectedRetryWait.resolve_wait_with_source

    def spied_resolve(self: GoogleDirectedRetryWait, retry_state: RetryCallState) -> tuple[float, str]:
        wait_s, src = orig_resolve(self, retry_state)
        observed_by_attempt.setdefault(retry_state.attempt_number, []).append(wait_s)
        return wait_s, src

    monkeypatch.setattr(GoogleDirectedRetryWait, "resolve_wait_with_source", spied_resolve)

    err_503 = _make_upstream_error(503, "UNAVAILABLE")
    calls = 0

    def _flaky(_effective_timeout: float | None):
        nonlocal calls
        calls += 1
        clock["t"] += 2.0
        if calls <= 2:
            raise err_503
        return AIMessage(content="ok")

    with caplog.at_level(logging.WARNING):
        res = run_gemini_call_with_retry(
            invoke_fn=_flaky,
            model_name="gemini-3.8-flash",
            stage="gemini_chat",
            operation="jitter_consistency",
            max_attempts=4,
            deadline_at=170.0,
            per_call_timeout_seconds=40.0,
        )

    assert res.content == "ok"
    assert calls == 3
    assert len(actual_sleeps) == 2

    logged_delays = [
        float(m)
        for m in re.findall(r"gemini_retry_decision.*?delay_seconds=([0-9.]+)", caplog.text)
    ]
    assert len(logged_delays) == 2

    # Attempt 1: every stop check, logged delay_seconds, and actual sleep match (rounded to 2 decimals in log)
    assert len(observed_by_attempt[1]) >= 3
    assert len(set(observed_by_attempt[1])) == 1
    assert observed_by_attempt[1][0] == actual_sleeps[0]
    assert logged_delays[0] == pytest.approx(actual_sleeps[0], abs=0.01)

    # Attempt 2: newly calculated (exp_base=2 => >= 2.0s, distinct from Attempt 1), consistent across all checks/sleep
    assert len(observed_by_attempt[2]) >= 3
    assert len(set(observed_by_attempt[2])) == 1
    assert observed_by_attempt[2][0] == actual_sleeps[1]
    assert logged_delays[1] == pytest.approx(actual_sleeps[1], abs=0.01)
    assert actual_sleeps[1] >= 2.0
    assert actual_sleeps[1] != actual_sleeps[0]

    # Retry-After header still resolves deterministically and accurately
    wait_helper = GoogleDirectedRetryWait(max_wait_seconds=12.0)
    err_retry_after = _make_upstream_error(503, "UNAVAILABLE", headers={"Retry-After": "7"})
    retry_state = RetryCallState(retry_object=None, fn=None, args=(), kwargs={})  # type: ignore[arg-type]
    retry_state.set_exception((type(err_retry_after), err_retry_after, err_retry_after.__traceback__))
    ra_wait, ra_src = wait_helper.resolve_wait_with_source(retry_state)
    assert ra_src == "retry_after_header"
    assert ra_wait == 7.0
    assert wait_helper(retry_state) == 7.0


def test_504_3_b_embedding_deadline_clamping_pacing_and_non_deadline_preservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """504.3-B: Query embedding enforces deadline minus reserve, includes pacing delays, and preserves non-deadline calls."""
    import app.services.embedding_service as emb_mod

    clock = {"t": 500.0}
    sleeps: list[float] = []

    def sim_sleep(secs: float) -> None:
        sleeps.append(float(secs))
        clock["t"] += float(secs)

    monkeypatch.setattr(emb_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr("tenacity.nap.time.sleep", sim_sleep)

    observed_timeouts: list[dict] = []

    def embed_handler(req: httpx.Request) -> httpx.Response:
        observed_timeouts.append(
            {
                "read": req.extensions.get("timeout", {}).get("read"),
                "x_server_timeout": req.headers.get("x-server-timeout"),
            }
        )
        return httpx.Response(
            200,
            json={"embeddings": [{"values": [1.0, 0.0, 0.0, 0.0]}]},
            request=req,
        )

    sdk_embed = GoogleGenerativeAIEmbeddings(
        model="gemini-embedding-001",
        api_key="fixture-nonreal-gemini-token-012345",
        task_type="RETRIEVAL_QUERY",
        client_args={"timeout": 45.0, "transport": httpx.MockTransport(embed_handler)},
    )

    limiter = SharedEmbeddingRateLimiter(
        min_interval_seconds=1.0,
        clock=lambda: clock["t"],
        sleep_fn=sim_sleep,
    )
    svc = EmbeddingService(
        document_client=sdk_embed,
        query_client=sdk_embed,
        rate_limiter=limiter,
    )

    # 1) Sufficient deadline (10.0s remaining, 1.0s reserve, 0 pacing delay) -> clamps effective timeout to 9.0s (< 45.0s)
    vec1 = svc.embed_query("sufficient budget", deadline_at=clock["t"] + 10.0, use_cache=False)
    assert vec1 == [1.0, 0.0, 0.0, 0.0]
    assert observed_timeouts[-1]["read"] == pytest.approx(9.0)
    assert int(observed_timeouts[-1]["x_server_timeout"]) <= 9

    # 2) Immediately re-querying within pacing interval (pacing wait = 0.8s): advance clock 0.2s -> 0.8s wait needed
    clock["t"] += 0.2
    http_count_before = len(observed_timeouts)
    sleeps.clear()
    # Remaining = 2.5s -> after 0.8s pacing wait only 1.7s left (<= 2.0s minimum) -> rejected BEFORE sleeping/HTTP!
    with pytest.raises(AppException) as exc_tight:
        svc.embed_query("pacing eats budget", deadline_at=clock["t"] + 2.5, use_cache=False)
    assert exc_tight.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_tight.value.code == "embedding_timeout"
    assert len(observed_timeouts) == http_count_before
    assert sleeps == []

    # 3) Sufficient budget WITH 0.8s pacing delay -> waits 0.8s and clamps timeout to (10.0 - 0.8 - 1.0) = 8.2s
    vec2 = svc.embed_query("pacing fits budget", deadline_at=clock["t"] + 10.0, use_cache=False)
    assert vec2 == [1.0, 0.0, 0.0, 0.0]
    assert sleeps == [pytest.approx(0.8)]
    assert observed_timeouts[-1]["read"] == pytest.approx(8.2)
    assert observed_timeouts[-1]["read"] <= 10.0 - 0.8 - 1.0 + 1e-6
    # Precise ms HTTP timeout is preserved while X-Server-Timeout floors instead of ceiling to 9s
    assert observed_timeouts[-1]["x_server_timeout"] == "8"

    # 4) Insufficient time outright (1.5s left, 0 pacing delay after >1s) -> 0 HTTP requests
    clock["t"] += 5.0
    http_count_before = len(observed_timeouts)
    with pytest.raises(AppException) as exc_short:
        svc.embed_query("too short", deadline_at=clock["t"] + 1.5, use_cache=False)
    assert exc_short.value.code == "embedding_timeout"
    assert len(observed_timeouts) == http_count_before

    # 5) Non-deadline embed_query & embed_texts preserve original client behavior (no deadline clamp injected)
    sleeps.clear()
    svc.embed_query("no deadline query", use_cache=False)
    assert observed_timeouts[-1]["read"] is None  # Custom sdk_embed had no per-request HttpOptions override
    svc.embed_texts(["non-deadline doc chunk"])
    assert observed_timeouts[-1]["read"] is None
    # Also verify create_gemini_embeddings_client propagates 45.0s default timeout to google-genai HttpOptions
    from app.services.embedding_service import create_gemini_embeddings_client

    default_client = create_gemini_embeddings_client(task_type="RETRIEVAL_QUERY")
    assert default_client.client._api_client._http_options.timeout == 45000


def test_504_3_c_mixed_retrieval_503_504_bounded_retry_respects_deadline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """504.3-C: Retrieval (3.5s) + 503 (5.6s) + 504 (38.9s) + 1 bounded 504 retry honors 70s deadline cleanly."""
    import app.services.embedding_service as emb_mod
    import app.services.rag_service as rag_mod

    clock = {"t": 1000.0}
    actual_sleeps: list[float] = []

    def sim_sleep(secs: float) -> None:
        actual_sleeps.append(float(secs))
        clock["t"] += float(secs)

    monkeypatch.setattr("tenacity.nap.time.sleep", sim_sleep)
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(emb_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 70.0)
    monkeypatch.setattr(settings, "GEMINI_CHAT_TIMEOUT_SECONDS", 40.0)
    monkeypatch.setattr(settings, "GEMINI_CHAT_MAX_RETRY_ATTEMPTS", 4)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-mixed-503-504")

    embed_timeouts: list[float | None] = []

    def slow_query_embed_handler(req: httpx.Request) -> httpx.Response:
        embed_timeouts.append(req.extensions.get("timeout", {}).get("read"))
        clock["t"] += 3.53  # Simulate 3.53s retrieval embedding phase
        return httpx.Response(
            200,
            json={"embeddings": [{"values": [1.0, 0.0, 0.0, 0.0]}]},
            request=req,
        )

    sdk_query_embed = GoogleGenerativeAIEmbeddings(
        model="gemini-embedding-001",
        api_key="fixture-nonreal-gemini-token-012345",
        task_type="RETRIEVAL_QUERY",
        client_args={"timeout": 45.0, "transport": httpx.MockTransport(slow_query_embed_handler)},
    )
    embedder = EmbeddingService(
        query_client=sdk_query_embed,
        rate_limiter=SharedEmbeddingRateLimiter(
            min_interval_seconds=0.0,
            clock=lambda: clock["t"],
            sleep_fn=sim_sleep,
        ),
    )

    chat_requests: list[float | None] = []

    def mixed_chat_handler(req: httpx.Request) -> httpx.Response:
        chat_requests.append(req.extensions.get("timeout", {}).get("read"))
        call_idx = len(chat_requests)
        if call_idx == 1:
            clock["t"] += 5.64  # Attempt 1: 503 UNAVAILABLE (~60.83s remaining)
            return httpx.Response(
                503,
                json={"error": {"code": 503, "status": "UNAVAILABLE", "message": "Overloaded"}},
                request=req,
            )
        if call_idx == 2:
            clock["t"] += 38.875  # Attempt 2: 504 DEADLINE_EXCEEDED (~20s remaining)
            return httpx.Response(
                504,
                json={"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "Deadline"}},
                request=req,
            )
        # Attempt 3: bounded 504 retry with dynamically clamped timeout (< 20s)
        clock["t"] += 15.0
        return httpx.Response(
            504,
            json={"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "Deadline"}},
            request=req,
        )

    sdk_chat = ChatGoogleGenerativeAI(
        model="gemini-3.8-flash",
        api_key="fixture-nonreal-gemini-token-012345",
        max_tokens=2048,
        max_retries=0,
        request_timeout=40.0,
        client_args={"timeout": 40.0, "transport": httpx.MockTransport(mixed_chat_handler)},
        response_mime_type="application/json",
    )

    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=sdk_chat)
    start_t = clock["t"]
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="Simulate mixed 503 then 504 timeline",
                    owner_id="u-mixed-503-504",
                    document_ids=[doc_id],
                )
            )
    total_elapsed = clock["t"] - start_t

    assert exc_info.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_info.value.code == "chat_timeout"
    assert len(embed_timeouts) == 1
    assert embed_timeouts[0] == pytest.approx(45.0)  # min(45.0, 70.0 - 1.0)
    # 503 on Attempt 1 + 504 on Attempt 2 + 1 bounded 504 retry on Attempt 3 = 3 total chat requests
    assert len(chat_requests) == 3
    assert chat_requests[0] == pytest.approx(40.0)
    assert chat_requests[1] == pytest.approx(40.0)
    # Attempt 3 timeout strictly clamped below remaining budget - 1s reserve (cannot be 40.0s)
    assert chat_requests[2] is not None and chat_requests[2] < 22.0
    assert total_elapsed <= 70.0
    assert "retry_decision=stop_504_retry_limit" in caplog.text

    logged_delays = [
        float(m)
        for m in re.findall(r"gemini_retry_decision.*?delay_seconds=([0-9.]+)", caplog.text)
    ]
    assert len(logged_delays) == 2
    assert len(actual_sleeps) == 2
    assert logged_delays[0] == pytest.approx(actual_sleeps[0], abs=0.01)
    assert logged_delays[1] == pytest.approx(actual_sleeps[1], abs=0.01)


def test_504_3_d_wire_45s_retry_tightening_and_concurrent_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """504.3-D: Wire-level 45s default, retry timeout tightening, and concurrent per-request isolation."""
    import app.services.embedding_service as emb_mod
    from app.services.embedding_service import create_gemini_embeddings_client

    clock = {"t": 2000.0}
    clock_lock = threading.Lock()

    def sync_now() -> float:
        with clock_lock:
            return clock["t"]

    def sim_sleep(secs: float) -> None:
        with clock_lock:
            clock["t"] += float(secs)

    monkeypatch.setattr(emb_mod.time, "monotonic", sync_now)
    monkeypatch.setattr("tenacity.nap.time.sleep", sim_sleep)

    # 1) Wire-level verification that create_gemini_embeddings_client emits 45.0s + X-Server-Timeout=45
    wire_calls: list[dict] = []

    def wire_45s_handler(req: httpx.Request) -> httpx.Response:
        wire_calls.append(
            {
                "read": req.extensions.get("timeout", {}).get("read"),
                "x_server_timeout": req.headers.get("x-server-timeout"),
            }
        )
        return httpx.Response(
            200,
            json={"embeddings": [{"values": [1.0, 0.0, 0.0, 0.0]}]},
            request=req,
        )

    prod_q = create_gemini_embeddings_client(task_type="RETRIEVAL_QUERY")
    prod_d = create_gemini_embeddings_client(task_type="RETRIEVAL_DOCUMENT")
    prod_q.client._api_client._httpx_client = httpx.Client(
        transport=httpx.MockTransport(wire_45s_handler),
        timeout=prod_q.client._api_client._httpx_client.timeout,
    )
    prod_d.client._api_client._httpx_client = httpx.Client(
        transport=httpx.MockTransport(wire_45s_handler),
        timeout=prod_d.client._api_client._httpx_client.timeout,
    )
    svc_wire = EmbeddingService(
        document_client=prod_d,
        query_client=prod_q,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    assert svc_wire.embed_query("wire default query", use_cache=False) == [1.0, 0.0, 0.0, 0.0]
    assert wire_calls[-1] == {"read": 45.0, "x_server_timeout": "45"}
    assert svc_wire.embed_texts(["wire default doc"]) == [[1.0, 0.0, 0.0, 0.0]]
    assert wire_calls[-1] == {"read": 45.0, "x_server_timeout": "45"}

    # 2) Multi-attempt retry inside embed_query tightens Attempt 2 timeout below remaining - reserve
    retry_wire: list[dict] = []

    def retry_tighten_handler(req: httpx.Request) -> httpx.Response:
        retry_wire.append(
            {
                "read": req.extensions.get("timeout", {}).get("read"),
                "x_server_timeout": req.headers.get("x-server-timeout"),
            }
        )
        if len(retry_wire) == 1:
            sim_sleep(10.0)
            return httpx.Response(
                503,
                json={"error": {"code": 503, "status": "UNAVAILABLE", "message": "Overloaded"}},
                request=req,
            )
        return httpx.Response(
            200,
            json={"embeddings": [{"values": [0.5, 0.5, 0.0, 0.0]}]},
            request=req,
        )

    retry_q = create_gemini_embeddings_client(task_type="RETRIEVAL_QUERY")
    retry_q.client._api_client._httpx_client = httpx.Client(
        transport=httpx.MockTransport(retry_tighten_handler),
        timeout=45.0,
    )
    svc_retry = EmbeddingService(
        query_client=retry_q,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    vec_retried = svc_retry.embed_query(
        "retry tightening",
        deadline_at=sync_now() + 25.0,
        use_cache=False,
    )
    assert vec_retried == [0.5, 0.5, 0.0, 0.0]
    assert len(retry_wire) == 2
    assert retry_wire[0]["read"] == pytest.approx(24.0)
    assert retry_wire[0]["x_server_timeout"] == "24"
    # Attempt 2 ran after 10s Attempt 1 + 1..2s jitter sleep (~12-13s remaining after 1s reserve)
    assert retry_wire[1]["read"] is not None
    assert 10.0 <= retry_wire[1]["read"] <= 13.0
    assert int(retry_wire[1]["x_server_timeout"]) <= int(retry_wire[1]["read"])

    # 3) Concurrent threads sharing one EmbeddingService keep distinct HttpOptions timeouts without cross-mutation
    monkeypatch.setattr(emb_mod.time, "monotonic", lambda: 3000.0)
    concurrent_seen: dict[str, dict] = {}
    concurrent_lock = threading.Lock()
    in_flight_barrier = threading.Barrier(2, timeout=3.0)

    def concurrent_handler(req: httpx.Request) -> httpx.Response:
        body_text = req.content.decode("utf-8")
        key = "tight" if "tight_query" in body_text else "wide"
        in_flight_barrier.wait()
        with concurrent_lock:
            concurrent_seen[key] = {
                "read": req.extensions.get("timeout", {}).get("read"),
                "x_server_timeout": req.headers.get("x-server-timeout"),
            }
        return httpx.Response(
            200,
            json={"embeddings": [{"values": [1.0, 0.0, 0.0, 0.0]}]},
            request=req,
        )

    conc_q = create_gemini_embeddings_client(task_type="RETRIEVAL_QUERY")
    conc_q.client._api_client._httpx_client = httpx.Client(
        transport=httpx.MockTransport(concurrent_handler),
        timeout=45.0,
    )
    svc_conc = EmbeddingService(
        query_client=conc_q,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_tight = pool.submit(
            svc_conc.embed_query,
            "tight_query",
            deadline_at=3000.0 + 9.4,  # effective_timeout = 8.4s -> X-Server-Timeout=8
            use_cache=False,
        )
        f_wide = pool.submit(
            svc_conc.embed_query,
            "wide_query",
            deadline_at=3000.0 + 22.7,  # effective_timeout = 21.7s -> X-Server-Timeout=21
            use_cache=False,
        )
        assert f_tight.result() == [1.0, 0.0, 0.0, 0.0]
        assert f_wide.result() == [1.0, 0.0, 0.0, 0.0]

    assert concurrent_seen["tight"]["read"] == pytest.approx(8.4)
    assert concurrent_seen["tight"]["x_server_timeout"] == "8"
    assert concurrent_seen["wide"]["read"] == pytest.approx(21.7)
    assert concurrent_seen["wide"]["x_server_timeout"] == "21"
    # Shared client's own default HttpOptions.timeout remains untouched (45000 ms)
    assert conc_q.client._api_client._http_options.timeout == 45000
