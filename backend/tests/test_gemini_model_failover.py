"""Deterministic offline regression tests for Gemini automatic model failover."""

import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from uuid import uuid4

from fastapi import status
from fastapi.testclient import TestClient
from google.genai.errors import APIError
import httpx
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import _handle_client_error, _handle_server_error
import pytest

from app.api.v1.endpoints.chat import get_rag_service
from app.core.config import Settings, settings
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
    SharedEmbeddingRateLimiter,
    clear_query_embedding_cache,
)
from app.services.indexing_service import index_document
from app.services.rag_service import RagService
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_upstream_error(
    status_code: int,
    rpc_status: str,
    headers: dict[str, str] | None = None,
    details: list[dict] | None = None,
) -> Exception:
    req = httpx.Request(
        "POST",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
    )
    payload: dict = {"error": {"code": status_code, "message": "upstream", "status": rpc_status}}
    if details:
        payload["error"]["details"] = details
    resp = httpx.Response(status_code, headers=headers or {}, json=payload, request=req)
    try:
        APIError.raise_for_response(resp)
    except APIError as sdk_err:
        try:
            if 400 <= status_code < 500:
                _handle_client_error(sdk_err, {})  # type: ignore[arg-type]
            else:
                _handle_server_error(sdk_err)  # type: ignore[arg-type]
        except Exception as lc_err:
            return lc_err
    raise AssertionError("Expected APIError")


class _FixedEmbedder:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]


def _seed_doc(mongo_db: InMemoryAsyncMongoDatabase, tmp_path: Path, owner_id: str = "u-failover") -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%failover")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "failover_guide.pdf",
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
                "content": "DocuSense primary revenue reached $4.2M with 99.9% uptime SLA.",
                "char_count": 63,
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
    monkeypatch.setattr(settings, "GEMINI_CHAT_FALLBACK_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    yield
    clear_query_embedding_cache()


def test_1_and_14_settings_config_and_primary_success_skips_fallback(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1 & 14. Config declares GEMINI_CHAT_FALLBACK_MODEL; primary success never calls fallback."""
    cfg = Settings(_env_file=None)
    assert cfg.GEMINI_CHAT_MODEL == "gemini-3.8-flash"
    assert cfg.GEMINI_CHAT_FALLBACK_MODEL == "gemini-3.5-flash-lite"
    assert Settings(_env_file=None, GEMINI_CHAT_FALLBACK_MODEL="   ").GEMINI_CHAT_FALLBACK_MODEL is None

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class PrimaryOk:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Revenue reached $4.2M.",
                        "cited_chunk_ids": [1],
                        "insufficient_context": False,
                    }
                )
            )

    class FallbackNeverCalled:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise AssertionError("Fallback should never be called when primary succeeds")

    p = PrimaryOk()
    f = FallbackNeverCalled()
    rag = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=p,
        fallback_chat_model_name="gemini-3.5-flash-lite",
        fallback_chat_client=f,
    )
    with caplog.at_level(logging.INFO):
        res = asyncio.run(
            rag.answer_question(
                mongo_db=mongo_db,
                question="What was primary revenue?",
                owner_id="u-failover",
                document_ids=[doc_id],
            )
        )
    assert p.calls == 1
    assert f.calls == 0
    assert res.model == "gemini-3.8-flash"
    assert res.fallback_used is False
    assert "final_model=gemini-3.8-flash" in caplog.text
    assert "fallback_used=false" in caplog.text


def test_2_9_10_primary_503_triggers_fallback_preserving_context_and_citations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """2, 9 & 10. Primary 503 fails over immediately after 1 attempt, passes exact messages, and maps citations."""
    import app.services.rag_service as rag_mod

    clock = {"t": 100.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_503 = _make_upstream_error(503, "UNAVAILABLE", headers={"x-goog-request-id": "req-prim-503"})

    primary_messages: list = []
    fallback_messages: list = []

    class Primary503:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, msgs):
            self.calls += 1
            primary_messages.append(list(msgs))
            clock["t"] += 3.5
            raise err_503

    class FallbackOk:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, msgs):
            self.calls += 1
            fallback_messages.append(list(msgs))
            clock["t"] += 2.0
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Failover confirmed $4.2M revenue and 99.9% uptime.",
                        "cited_chunk_ids": [1],
                        "insufficient_context": False,
                    }
                )
            )

    p = Primary503()
    f = FallbackOk()
    rag = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=p,
        fallback_chat_model_name="gemini-3.5-flash-lite",
        fallback_chat_client=f,
    )
    with caplog.at_level(logging.INFO):
        res = asyncio.run(
            rag.answer_question(
                mongo_db=mongo_db,
                question="What is the SLA uptime?",
                owner_id="u-failover",
                document_ids=[doc_id],
            )
        )

    assert p.calls == 1
    assert f.calls == 1
    assert res.model == "gemini-3.5-flash-lite"
    assert res.primary_model == "gemini-3.8-flash"
    assert res.fallback_used is True
    assert "99.9% uptime" in res.answer
    # Exact same system + human messages & retrieved <source> chunks sent to fallback
    assert len(primary_messages) == 1 and len(fallback_messages) == 1
    assert [m.content for m in fallback_messages[0]] == [m.content for m in primary_messages[0]]
    assert "failover_guide.pdf" in fallback_messages[0][1].content
    # Grounded citations processed properly
    assert len(res.citations) == 1
    assert res.citations[0].document_id == doc_id
    assert res.citations[0].original_filename == "failover_guide.pdf"
    assert res.citations[0].page_number == 1
    assert res.citations[0].chunk_id == 1
    # Observability logs
    assert "gemini_chat_fallback_activated" in caplog.text
    assert "primary_model=gemini-3.8-flash" in caplog.text
    assert "fallback_model=gemini-3.5-flash-lite" in caplog.text
    assert "model_role=primary" in caplog.text
    assert "model_role=fallback" in caplog.text
    assert "final_model=gemini-3.5-flash-lite" in caplog.text
    assert "fixture-nonreal-gemini-token" not in caplog.text


def test_3_and_5_primary_504_failover_within_deadline_and_skip_when_insufficient(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """3 & 5. Primary 504 fails over when budget suffices (clamping timeout) and skips fallback when too tight."""
    import app.services.rag_service as rag_mod

    clock = {"t": 200.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 70.0)
    monkeypatch.setattr(settings, "GEMINI_CHAT_TIMEOUT_SECONDS", 40.0)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    # Case A: Primary 504 in 27s -> 43s remaining -> fallback runs with clamped timeout (<= 40s) and succeeds
    seen_primary: list[float | None] = []
    seen_fallback: list[float | None] = []

    def prim_504_handler(req: httpx.Request) -> httpx.Response:
        seen_primary.append(req.extensions.get("timeout", {}).get("read"))
        clock["t"] += 27.0
        return httpx.Response(
            504,
            json={"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "Deadline"}},
            request=req,
        )

    def fb_ok_handler(req: httpx.Request) -> httpx.Response:
        seen_fallback.append(req.extensions.get("timeout", {}).get("read"))
        clock["t"] += 4.0
        payload = json.dumps(
            {
                "answer": "Recovered via fallback after primary 504.",
                "cited_chunk_ids": [1],
                "insufficient_context": False,
            }
        )
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": payload}], "role": "model"}, "finishReason": "STOP"}]},
            request=req,
        )

    p_sdk = ChatGoogleGenerativeAI(
        model="gemini-3.8-flash",
        api_key="fixture-nonreal-gemini-token-012345",
        max_retries=0,
        request_timeout=40.0,
        client_args={"timeout": 40.0, "transport": httpx.MockTransport(prim_504_handler)},
        response_mime_type="application/json",
    )
    f_sdk = ChatGoogleGenerativeAI(
        model="gemini-3.5-flash-lite",
        api_key="fixture-nonreal-gemini-token-012345",
        max_retries=0,
        request_timeout=40.0,
        client_args={"timeout": 40.0, "transport": httpx.MockTransport(fb_ok_handler)},
        response_mime_type="application/json",
    )
    rag_ok = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=p_sdk,
        fallback_chat_model_name="gemini-3.5-flash-lite",
        fallback_chat_client=f_sdk,
    )
    res = asyncio.run(
        rag_ok.answer_question(
            mongo_db=mongo_db,
            question="Test 504 failover within deadline?",
            owner_id="u-failover",
            document_ids=[doc_id],
        )
    )
    assert len(seen_primary) == 1
    assert len(seen_fallback) == 1
    assert res.model == "gemini-3.5-flash-lite"
    assert res.fallback_used is True

    # Case B: Primary 504 consumes 58s of 70s budget (12s < 15s + 1s reserve) -> fallback NOT started
    clock["t"] = 300.0
    fb_called = 0

    def prim_58s_handler(req: httpx.Request) -> httpx.Response:
        clock["t"] += 58.0
        return httpx.Response(
            504,
            json={"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "Deadline"}},
            request=req,
        )

    def fb_should_not_run(req: httpx.Request) -> httpx.Response:
        nonlocal fb_called
        fb_called += 1
        return httpx.Response(500, json={"error": {"code": 500, "message": "unexpected"}}, request=req)

    p_tight = ChatGoogleGenerativeAI(
        model="gemini-3.8-flash",
        api_key="fixture-nonreal-gemini-token-012345",
        max_retries=0,
        request_timeout=40.0,
        client_args={"timeout": 40.0, "transport": httpx.MockTransport(prim_58s_handler)},
        response_mime_type="application/json",
    )
    f_tight = ChatGoogleGenerativeAI(
        model="gemini-3.5-flash-lite",
        api_key="fixture-nonreal-gemini-token-012345",
        max_retries=0,
        request_timeout=40.0,
        client_args={"timeout": 40.0, "transport": httpx.MockTransport(fb_should_not_run)},
        response_mime_type="application/json",
    )
    rag_tight = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=p_tight,
        fallback_chat_model_name="gemini-3.5-flash-lite",
        fallback_chat_client=f_tight,
    )
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_tight:
            asyncio.run(
                rag_tight.answer_question(
                    mongo_db=mongo_db,
                    question="Tight deadline blocks fallback?",
                    owner_id="u-failover",
                    document_ids=[doc_id],
                )
            )
    assert fb_called == 0
    assert exc_tight.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_tight.value.code == "chat_timeout"
    assert "gemini_chat_fallback_skipped" in caplog.text
    assert "reason=insufficient_deadline" in caplog.text


def test_4_6_7_bounded_503_failure_retry_after_invalid_fallback_and_auth_no_failover(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4, 6 & 7. Bounded 503+503 failure, Retry-After honored, invalid fallback stops fast, auth/4xx skips failover."""
    import app.services.rag_service as rag_mod

    clock = {"t": 400.0}
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: (sleeps.append(float(s)), clock.__setitem__("t", clock["t"] + float(s)))[0])
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    # 4) Primary 503 (with Retry-After=2) -> honors 2s wait -> Fallback 503 fails bounded (<=2 calls, never loops back)
    class Count503:
        def __init__(self, err: Exception) -> None:
            self.calls = 0
            self.err = err

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 2.0
            raise self.err

    p503 = Count503(_make_upstream_error(503, "UNAVAILABLE", headers={"Retry-After": "2"}))
    f503 = Count503(_make_upstream_error(503, "UNAVAILABLE"))
    rag_both_503 = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=p503,
        fallback_chat_model_name="gemini-3.5-flash-lite",
        fallback_chat_client=f503,
    )
    with pytest.raises(AppException) as exc_both:
        asyncio.run(
            rag_both_503.answer_question(
                mongo_db=mongo_db,
                question="Both providers unavailable?",
                owner_id="u-failover",
                document_ids=[doc_id],
            )
        )
    assert p503.calls == 1
    assert 1 <= f503.calls <= 2
    assert sleeps[0] == pytest.approx(2.0)  # Honored Retry-After before fallback
    assert exc_both.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_both.value.code == "chat_upstream_unavailable"
    assert "providers are temporarily unavailable" in exc_both.value.message.lower()

    # 6) Invalid fallback model (404 NOT_FOUND) -> fails cleanly at 1 fallback call, no retry loop
    p_trigger = Count503(_make_upstream_error(503, "UNAVAILABLE"))
    f_invalid = Count503(_make_upstream_error(404, "NOT_FOUND"))
    rag_invalid_fb = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=p_trigger,
        fallback_chat_model_name="gemini-invalid-model-404",
        fallback_chat_client=f_invalid,
    )
    with pytest.raises(AppException) as exc_inv:
        asyncio.run(
            rag_invalid_fb.answer_question(
                mongo_db=mongo_db,
                question="Invalid fallback model?",
                owner_id="u-failover",
                document_ids=[doc_id],
            )
        )
    assert p_trigger.calls == 1
    assert f_invalid.calls == 1
    assert exc_inv.value.status_code == status.HTTP_502_BAD_GATEWAY
    assert exc_inv.value.code == "chat_invalid_request"
    assert "gemini-invalid-model-404" in exc_inv.value.message

    # 7) Auth error (403) and permanent 400 on primary -> NO failover
    for code, rpc, expected_app_code in (
        (403, "PERMISSION_DENIED", "chat_auth_failed"),
        (400, "INVALID_ARGUMENT", "chat_invalid_request"),
    ):
        p_perm = Count503(_make_upstream_error(code, rpc))
        f_unused = Count503(_make_upstream_error(503, "UNAVAILABLE"))
        rag_perm = RagService(
            similarity_threshold=0.1,
            embedding_service=embedder,
            chat_client=p_perm,
            fallback_chat_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=f_unused,
        )
        with pytest.raises(AppException) as exc_perm:
            asyncio.run(
                rag_perm.answer_question(
                    mongo_db=mongo_db,
                    question="No failover on auth/4xx?",
                    owner_id="u-failover",
                    document_ids=[doc_id],
                )
            )
        assert p_perm.calls == 1
        assert f_unused.calls == 0
        assert exc_perm.value.code == expected_app_code


def test_8_concurrent_requests_keep_model_and_client_config_isolated(
    tmp_path: Path,
) -> None:
    """8. Concurrent requests on one shared RagService isolate primary vs fallback models cleanly."""
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-conc-failover")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_503 = _make_upstream_error(503, "UNAVAILABLE")
    barrier = threading.Barrier(2, timeout=3.0)

    class ConcurrentPrimary:
        def invoke(self, msgs):
            barrier.wait()
            if "trigger_fallback" in msgs[1].content:
                raise err_503
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Primary answered request B.",
                        "cited_chunk_ids": [1],
                        "insufficient_context": False,
                    }
                )
            )

    class ConcurrentFallback:
        def invoke(self, _msgs):
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Fallback answered request A.",
                        "cited_chunk_ids": [1],
                        "insufficient_context": False,
                    }
                )
            )

    shared_rag = RagService(
        chat_model_name="gemini-3.8-flash",
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=ConcurrentPrimary(),
        fallback_chat_model_name="gemini-3.5-flash-lite",
        fallback_chat_client=ConcurrentFallback(),
    )

    async def _run_both():
        return await asyncio.gather(
            shared_rag.answer_question(
                mongo_db=mongo_db,
                question="trigger_fallback query A",
                owner_id="u-conc-failover",
                document_ids=[doc_id],
            ),
            shared_rag.answer_question(
                mongo_db=mongo_db,
                question="normal query B",
                owner_id="u-conc-failover",
                document_ids=[doc_id],
            ),
        )

    res_a, res_b = asyncio.run(_run_both())
    assert res_a.model == "gemini-3.5-flash-lite"
    assert res_a.fallback_used is True
    assert "Fallback answered" in res_a.answer
    assert res_b.model == "gemini-3.8-flash"
    assert res_b.fallback_used is False
    assert "Primary answered" in res_b.answer
    assert shared_rag.chat_model_name == "gemini-3.8-flash"
    assert shared_rag.fallback_chat_model_name == "gemini-3.5-flash-lite"


def test_11_12_13_session_persistence_failover_success_and_compensation_on_double_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """11, 12 & 13. MongoDB persists single user+assistant on failover success and compensates cleanly on failure."""
    import app.services.rag_service as rag_mod

    clock = {"t": 600.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-session-fo")
    session = asyncio.run(create_chat_session(mongo_db=mongo_db, owner_id="u-session-fo"))
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_503 = _make_upstream_error(503, "UNAVAILABLE")

    class PrimaryFails503:
        def invoke(self, _msgs):
            clock["t"] += 3.0
            raise err_503

    class FallbackSucceeds:
        def invoke(self, _msgs):
            clock["t"] += 2.0
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Persisted once via fallback model.",
                        "cited_chunk_ids": [1],
                        "insufficient_context": False,
                    }
                )
            )

    class FallbackAlso503:
        def invoke(self, _msgs):
            clock["t"] += 20.0
            raise err_503

    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: mongo_db
    app.dependency_overrides[get_current_owner_id] = lambda: "u-session-fo"
    app.dependency_overrides[get_rag_service] = lambda: RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=PrimaryFails503(),
        fallback_chat_model_name="gemini-3.5-flash-lite",
        fallback_chat_client=FallbackSucceeds(),
    )

    try:
        with TestClient(app) as client:
            # 11 & 12) Primary fails -> Fallback succeeds -> exactly 1 user + 1 assistant saved with fallback model_name
            ok_resp = client.post(
                f"/api/v1/chat/sessions/{session.id}/messages",
                json={"question": "Failover persistence test?", "document_ids": [doc_id]},
            )
            assert ok_resp.status_code == 200
            body = ok_resp.json()
            assert body["model"] == "gemini-3.5-flash-lite"
            assert body["assistant_message"]["model_name"] == "gemini-3.5-flash-lite"
            assert len(mongo_db[CHAT_MESSAGES_COLLECTION].docs) == 2
            roles = [d["role"] for d in mongo_db[CHAT_MESSAGES_COLLECTION].docs]
            assert roles.count("user") == 1
            assert roles.count("assistant") == 1

            # 13) Both primary and fallback fail -> existing messages untouched (no partial/duplicate turn added)
            app.dependency_overrides[get_rag_service] = lambda: RagService(
                similarity_threshold=0.1,
                embedding_service=embedder,
                chat_client=PrimaryFails503(),
                fallback_chat_model_name="gemini-3.5-flash-lite",
                fallback_chat_client=FallbackAlso503(),
            )
            fail_resp = client.post(
                f"/api/v1/chat/sessions/{session.id}/messages",
                json={"question": "Double failure rollback?", "document_ids": [doc_id]},
            )
            assert fail_resp.status_code == 503
            assert fail_resp.json()["error"]["code"] == "chat_upstream_unavailable"
            assert len(mongo_db[CHAT_MESSAGES_COLLECTION].docs) == 2
            saved_session = asyncio.run(
                mongo_db[CHAT_SESSIONS_COLLECTION].find_one({"_id": session.id})
            )
            assert saved_session is not None
            assert saved_session["message_count"] == 2
    finally:
        app.dependency_overrides.clear()


def test_retry_after_exact_honoring_unclipped_and_deadline_skip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Retry-After=2s & >12s are respected in full (including deadline_at=None), and oversized Retry-After skips fallback."""
    import app.services.rag_service as rag_mod

    clock = {"t": 800.0}
    sleeps: list[float] = []

    def sim_sleep(secs: float) -> None:
        sleeps.append(float(secs))
        clock["t"] += float(secs)

    monkeypatch.setattr("tenacity.nap.time.sleep", sim_sleep)
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="u-retry-after")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    def _ok_msg(text: str) -> AIMessage:
        return AIMessage(
            content=json.dumps(
                {
                    "answer": text,
                    "cited_chunk_ids": [1],
                    "insufficient_context": False,
                }
            )
        )

    class _Prim503WithHeader:
        def __init__(self, headers: dict[str, str] | None = None, cost_s: float = 2.0) -> None:
            self.calls = 0
            self.err = _make_upstream_error(503, "UNAVAILABLE", headers=headers)
            self.cost_s = cost_s

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += self.cost_s
            raise self.err

    class _FallbackSucceedsAfterWait:
        def __init__(self, min_dispatch_at: float) -> None:
            self.calls = 0
            self.min_dispatch_at = min_dispatch_at

        def invoke(self, _msgs):
            self.calls += 1
            assert clock["t"] >= self.min_dispatch_at - 1e-9
            return _ok_msg("Recovered after honoring Retry-After.")

    # 1) Retry-After=2s is respected in full before fallback succeeds
    sleeps.clear()
    clock["t"] = 800.0
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 40.0)
    fb_2 = _FallbackSucceedsAfterWait(min_dispatch_at=804.0)
    res_2 = asyncio.run(
        RagService(
            similarity_threshold=0.1,
            embedding_service=embedder,
            chat_client=_Prim503WithHeader({"Retry-After": "2"}, cost_s=2.0),
            fallback_chat_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=fb_2,
        ).answer_question(
            mongo_db=mongo_db,
            question="Retry-After 2s?",
            owner_id="u-retry-after",
            document_ids=[doc_id],
        )
    )
    assert sleeps == [2.0]
    assert fb_2.calls == 1
    assert res_2.fallback_used is True

    # 2) Retry-After=18s (> 12s) is NOT capped to 12s when remaining deadline fits (40s - 2s - 18s - 1s = 19s >= 6s)
    sleeps.clear()
    clock["t"] = 900.0
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 40.0)
    fb_18 = _FallbackSucceedsAfterWait(min_dispatch_at=920.0)
    with caplog.at_level(logging.WARNING):
        res_18 = asyncio.run(
            RagService(
                similarity_threshold=0.1,
                embedding_service=embedder,
                chat_client=_Prim503WithHeader({"Retry-After": "18"}, cost_s=2.0),
                fallback_chat_model_name="gemini-3.5-flash-lite",
                fallback_chat_client=fb_18,
            ).answer_question(
                mongo_db=mongo_db,
                question="Retry-After 18s?",
                owner_id="u-retry-after",
                document_ids=[doc_id],
            )
        )
    assert sleeps == [18.0]
    assert fb_18.calls == 1
    assert res_18.fallback_used is True
    assert "delay_seconds=18.00" in caplog.text

    # 3) With deadline_at=None, Retry-After=20s (> 12s) is still respected without shortening
    sleeps.clear()
    clock["t"] = 950.0
    fb_20_nodl = _FallbackSucceedsAfterWait(min_dispatch_at=972.0)
    rag_nodl = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=_Prim503WithHeader({"Retry-After": "20"}, cost_s=2.0),
        fallback_chat_model_name="gemini-3.5-flash-lite",
        fallback_chat_client=fb_20_nodl,
    )
    _resp, used_model, fb_used = rag_nodl._invoke_chat_with_failover(["msg"], deadline_at=None)
    assert sleeps == [20.0]
    assert fb_20_nodl.calls == 1
    assert used_model == "gemini-3.5-flash-lite"
    assert fb_used is True

    # 4) Retry-After=25s cannot fit 30s deadline (30 - 3 - 25 - 1 = 1s < 6s) -> skips fallback & preserves primary 503
    sleeps.clear()
    caplog.clear()
    clock["t"] = 1000.0
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 30.0)
    fb_skipped = _FallbackSucceedsAfterWait(min_dispatch_at=9999.0)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_skip:
            asyncio.run(
                RagService(
                    similarity_threshold=0.1,
                    embedding_service=embedder,
                    chat_client=_Prim503WithHeader({"Retry-After": "25"}, cost_s=3.0),
                    fallback_chat_model_name="gemini-3.5-flash-lite",
                    fallback_chat_client=fb_skipped,
                ).answer_question(
                    mongo_db=mongo_db,
                    question="Oversized Retry-After skips fallback?",
                    owner_id="u-retry-after",
                    document_ids=[doc_id],
                )
            )
    assert sleeps == []
    assert fb_skipped.calls == 0
    assert exc_skip.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_skip.value.code == "chat_upstream_unavailable"
    assert "gemini_chat_fallback_skipped" in caplog.text
    assert "reason=insufficient_deadline" in caplog.text

    # 5) Normal fallback without Retry-After activates immediately with zero wait
    sleeps.clear()
    clock["t"] = 1100.0
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 40.0)
    fb_normal = _FallbackSucceedsAfterWait(min_dispatch_at=1102.0)
    res_normal = asyncio.run(
        RagService(
            similarity_threshold=0.1,
            embedding_service=embedder,
            chat_client=_Prim503WithHeader(None, cost_s=2.0),
            fallback_chat_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=fb_normal,
        ).answer_question(
            mongo_db=mongo_db,
            question="Normal fallback without header?",
            owner_id="u-retry-after",
            document_ids=[doc_id],
        )
    )
    assert sleeps == []
    assert fb_normal.calls == 1
    assert res_normal.model == "gemini-3.5-flash-lite"
    assert res_normal.fallback_used is True
