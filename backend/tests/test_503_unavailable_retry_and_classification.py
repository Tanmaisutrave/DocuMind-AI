"""Offline regression tests for Gemini HTTP 503/502/504 retry handling and diagnostics."""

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
from langchain_google_genai._common import GoogleGenerativeAIError
from langchain_google_genai.chat_models import _handle_server_error
import pytest

from app.core.config import settings
from app.core.exceptions import AppException
from app.database.indexes import DOCUMENT_PAGES_COLLECTION, DOCUMENTS_COLLECTION
from app.services.embedding_service import (
    EmbeddingService,
    SharedEmbeddingRateLimiter,
    _is_transient_api_error,
    clear_query_embedding_cache,
)
from app.services.indexing_service import index_document
from app.services.rag_service import RagService, _classify_chat_error, _map_chat_error_and_diag
from app.services.summary_service import clear_summary_map_checkpoints, summarize_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_server_or_client_error(
    status_code: int,
    rpc_status: str,
    message: str = "Upstream error",
    headers: dict[str, str] | None = None,
    wrap_as_langchain_server: bool = False,
) -> Exception:
    req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/test")
    resp = httpx.Response(
        status_code,
        headers=headers or {},
        json={"error": {"code": status_code, "message": message, "status": rpc_status}},
        request=req,
    )
    try:
        APIError.raise_for_response(resp)
    except APIError as sdk_err:
        if wrap_as_langchain_server:
            try:
                _handle_server_error(sdk_err)  # type: ignore[arg-type]
            except Exception as lc_err:
                return lc_err
        return sdk_err
    raise AssertionError("Expected SDK APIError")


class _FixedEmbedder:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]


def _seed_indexed_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    tmp_path: Path,
    owner_id: str = "user-503-test",
    indexed: bool = True,
) -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%503test")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "system_spec.pdf",
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 512,
                "page_count": 2,
                "extracted_char_count": 140,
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
        mongo_db[DOCUMENT_PAGES_COLLECTION].insert_many(
            [
                {
                    "_id": str(uuid4()),
                    "document_id": doc_id,
                    "owner_id": owner_id,
                    "page_number": 1,
                    "content": "DocuSense retry subsystem handles upstream spikes safely.",
                    "char_count": 70,
                },
                {
                    "_id": str(uuid4()),
                    "document_id": doc_id,
                    "owner_id": owner_id,
                    "page_number": 2,
                    "content": "Fallback delays keep operations bounded inside deadlines.",
                    "char_count": 70,
                },
            ]
        )
    )
    if indexed:
        embedder = EmbeddingService(
            document_client=_FixedEmbedder(),
            query_client=_FixedEmbedder(),
            rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
        )
        asyncio.run(index_document(mongo_db, doc_id, owner_id=owner_id, embedding_service=embedder))
    return doc_id


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_query_embedding_cache()
    clear_summary_map_checkpoints()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    yield
    clear_query_embedding_cache()
    clear_summary_map_checkpoints()


def test_1_http_503_unavailable_retries_and_succeeds_for_chat_and_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1 & 7. HTTP 503/UNAVAILABLE (including Retry-After & opaque wrappers) retries and succeeds in chat + summary."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))

    # Opaque wrapper with NO '503' in outer str() must still classify as transient via __cause__
    opaque_503 = GoogleGenerativeAIError("Error calling model")
    opaque_503.__cause__ = _make_server_or_client_error(
        503,
        "UNAVAILABLE",
        headers={"Retry-After": "3"},
    )
    assert _is_transient_api_error(opaque_503) is True

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_indexed_doc(mongo_db, tmp_path, owner_id="user-503-a", indexed=True)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class Flaky503Chat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            if self.calls == 1:
                raise opaque_503
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Recovered after 503 high demand.",
                        "cited_chunk_ids": [1],
                        "insufficient_context": False,
                    }
                )
            )

    chat_client = Flaky503Chat()
    rag = RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=chat_client,
    )
    with caplog.at_level(logging.INFO):
        res_chat = asyncio.run(
            rag.answer_question(
                mongo_db=mongo_db,
                question="What happens on 503?",
                owner_id="user-503-a",
                document_ids=[doc_id],
            )
        )
    assert chat_client.calls == 2
    assert "Recovered after 503" in res_chat.answer
    assert sleeps == [3.0]
    assert "retry_decision=retry" in caplog.text
    assert "retry_reason=upstream_unavailable" in caplog.text
    assert "final_outcome=succeeded" in caplog.text

    # Summary path also retries wrapped SDK GoogleAPIError->ServerError(503) and succeeds
    sleeps.clear()
    caplog.clear()
    lc_503 = _make_server_or_client_error(
        503,
        "UNAVAILABLE",
        message="This model is currently experiencing high demand.",
        wrap_as_langchain_server=True,
    )

    class Flaky503Summary:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            if self.calls == 1:
                raise lc_503
            return AIMessage(content=json.dumps({"summary": "Summary succeeded after 503 retry."}))

    sum_client = Flaky503Summary()
    with caplog.at_level(logging.INFO):
        res_sum = asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="user-503-a",
                batch_char_limit=5000,
                chat_client=sum_client,
            )
        )
    assert sum_client.calls == 2
    assert "Summary succeeded after 503 retry." in res_sum.summary
    assert len(sleeps) == 1
    assert "retry_decision=retry" in caplog.text
    assert "retry_reason=upstream_unavailable" in caplog.text


def test_2_and_3_http_502_and_fast_504_deadline_exceeded_retry_and_succeed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2 & 3. HTTP 502 and fast HTTP 504 DEADLINE_EXCEEDED retry cleanly and succeed in chat & summary."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.rag_service as rag_mod

    clock = {"t": 100.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_indexed_doc(mongo_db, tmp_path, owner_id="user-502-504", indexed=True)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    err_502 = _make_server_or_client_error(502, "BAD_GATEWAY", wrap_as_langchain_server=True)
    err_504 = _make_server_or_client_error(504, "DEADLINE_EXCEEDED", wrap_as_langchain_server=True)
    assert _is_transient_api_error(err_502) is True
    assert _is_transient_api_error(err_504) is True

    # HTTP 502 -> success on chat
    class Flaky502Chat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 0.5
            if self.calls == 1:
                raise err_502
            return AIMessage(
                content=json.dumps({"answer": "502 recovered.", "cited_chunk_ids": [1], "insufficient_context": False})
            )

    chat_502 = Flaky502Chat()
    res_502 = asyncio.run(
        RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=chat_502).answer_question(
            mongo_db=mongo_db,
            question="Test 502 retry?",
            owner_id="user-502-504",
            document_ids=[doc_id],
        )
    )
    assert chat_502.calls == 2
    assert "502 recovered." in res_502.answer

    # Fast HTTP 504 DEADLINE_EXCEEDED -> success on summary
    class FlakyFast504Summary:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 0.4
            if self.calls == 1:
                raise err_504
            return AIMessage(content=json.dumps({"summary": "Fast 504 recovered summary."}))

    sum_504 = FlakyFast504Summary()
    res_504 = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            owner_id="user-502-504",
            batch_char_limit=5000,
            chat_client=sum_504,
        )
    )
    assert sum_504.calls == 2
    assert "Fast 504 recovered summary." in res_504.summary


def test_4_repeated_503_exhausts_retry_limit_and_logs_upstream_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """4 & 8. Repeated 503 UNAVAILABLE exhausts configured retries and classifies distinctly."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    monkeypatch.setattr(settings, "GEMINI_CHAT_MAX_RETRY_ATTEMPTS", 4)
    monkeypatch.setattr(settings, "SUMMARY_MAX_RETRY_ATTEMPTS", 3)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_indexed_doc(mongo_db, tmp_path, owner_id="user-503-exhaust", indexed=True)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    always_503 = _make_server_or_client_error(
        503,
        "UNAVAILABLE",
        message="This model is experiencing high demand. AIzaSySecretShouldNeverLeak",
        wrap_as_langchain_server=True,
    )

    class Always503Client:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise always_503

    chat_client = Always503Client()
    with caplog.at_level(logging.INFO):
        with pytest.raises(AppException) as exc_chat:
            asyncio.run(
                RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=chat_client).answer_question(
                    mongo_db=mongo_db,
                    question="Will 503 retry 4 times?",
                    owner_id="user-503-exhaust",
                    document_ids=[doc_id],
                )
            )
    assert chat_client.calls == 4
    assert exc_chat.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_chat.value.code == "chat_upstream_unavailable"
    assert "error_category=upstream_unavailable" in caplog.text
    assert "retry_decision=stop_max_attempts" in caplog.text
    assert "final_outcome=failed" in caplog.text
    assert "AIzaSySecretShouldNeverLeak" not in caplog.text
    assert "Will 503 retry 4 times?" not in caplog.text

    caplog.clear()
    sum_client = Always503Client()
    with caplog.at_level(logging.INFO):
        with pytest.raises(AppException) as exc_sum:
            asyncio.run(
                summarize_document(
                    mongo_db=mongo_db,
                    document_id=doc_id,
                    summary_type="brief",
                    owner_id="user-503-exhaust",
                    batch_char_limit=5000,
                    chat_client=sum_client,
                )
            )
    assert sum_client.calls == 3
    assert exc_sum.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_sum.value.code == "chat_upstream_unavailable"
    assert "stage=summary_direct" in caplog.text
    assert "retry_decision=stop_max_attempts" in caplog.text
    assert "error_category=upstream_unavailable" in caplog.text


def test_5_auth_and_invalid_request_never_retry_and_error_categories_stay_distinct(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """5 & 8. Permanent 401/403/400/404/422 errors run strictly once and all error categories stay distinct."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_indexed_doc(mongo_db, tmp_path, owner_id="user-perm-err", indexed=True)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    for http_code, rpc_status, expected_code, expected_cat in (
        (401, "UNAUTHENTICATED", "chat_auth_failed", "auth_failed"),
        (403, "PERMISSION_DENIED", "chat_auth_failed", "auth_failed"),
        (400, "INVALID_ARGUMENT", "chat_invalid_request", "invalid_request"),
        (404, "NOT_FOUND", "chat_invalid_request", "invalid_request"),
        (422, "FAILED_PRECONDITION", "chat_invalid_request", "invalid_request"),
    ):
        wrapped = GoogleGenerativeAIError("Provider error without numbers")
        wrapped.__cause__ = _make_server_or_client_error(http_code, rpc_status)
        assert _is_transient_api_error(wrapped) is False

        class PermClient:
            def __init__(self, err: Exception) -> None:
                self.err = err
                self.calls = 0

            def invoke(self, _msgs):
                self.calls += 1
                raise self.err

        pc = PermClient(wrapped)
        caplog.clear()
        with caplog.at_level(logging.INFO):
            with pytest.raises(AppException) as exc_info:
                asyncio.run(
                    RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=pc).answer_question(
                        mongo_db=mongo_db,
                        question="Permanent error test",
                        owner_id="user-perm-err",
                        document_ids=[doc_id],
                    )
                )
        assert pc.calls == 1
        assert exc_info.value.code == expected_code
        assert f"error_category={expected_cat}" in caplog.text
        assert "retry_decision=stop_permanent" in caplog.text

    # Verify full category distinctiveness in _map_chat_error_and_diag
    cases = [
        (_make_server_or_client_error(503, "UNAVAILABLE", wrap_as_langchain_server=True), "upstream_unavailable", "chat_upstream_unavailable"),
        (_make_server_or_client_error(502, "BAD_GATEWAY", wrap_as_langchain_server=True), "upstream_bad_gateway", "chat_upstream_bad_gateway"),
        (_make_server_or_client_error(504, "DEADLINE_EXCEEDED", wrap_as_langchain_server=True), "upstream_deadline_exceeded", "chat_timeout"),
        (httpx.ReadTimeout("socket read timeout"), "client_socket_timeout", "chat_timeout"),
        (httpx.ConnectError("connection refused"), "network_connection", "chat_network_error"),
        (_make_server_or_client_error(429, "RESOURCE_EXHAUSTED"), "rate_limited", "chat_rate_limited"),
        (_make_server_or_client_error(403, "PERMISSION_DENIED"), "auth_failed", "chat_auth_failed"),
        (_make_server_or_client_error(400, "INVALID_ARGUMENT"), "invalid_request", "chat_invalid_request"),
    ]
    for err, expected_cat, expected_code in cases:
        app_exc, diag = _map_chat_error_and_diag(err)
        assert diag["error_category"] == expected_cat
        assert app_exc.code == expected_code
        assert isinstance(_classify_chat_error(err), AppException)


def test_6_overall_deadline_prevents_additional_retry_for_503(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """6. Tight overall deadline blocks another 503 retry instead of sleeping past deadline."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))
    import app.services.rag_service as rag_mod

    clock = {"t": 100.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 15.0)
    monkeypatch.setattr(settings, "SUMMARY_REQUEST_DEADLINE_SECONDS", 15.0)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_indexed_doc(mongo_db, tmp_path, owner_id="user-dl-503", indexed=True)
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    err_503 = _make_server_or_client_error(
        503,
        "UNAVAILABLE",
        headers={"Retry-After": "12"},
        wrap_as_langchain_server=True,
    )

    class Slow503Client:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 8.0  # Only 7s left (< Retry-After 12s + 6s call budget)
            raise err_503

    sc = Slow503Client()
    with caplog.at_level(logging.INFO):
        with pytest.raises(AppException) as exc_chat:
            asyncio.run(
                RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=sc).answer_question(
                    mongo_db=mongo_db,
                    question="Deadline stop on 503?",
                    owner_id="user-dl-503",
                    document_ids=[doc_id],
                )
            )
    assert sc.calls == 1
    assert sleeps == []
    assert exc_chat.value.code == "chat_upstream_unavailable"
    assert "retry_decision=stop_deadline_budget" in caplog.text
