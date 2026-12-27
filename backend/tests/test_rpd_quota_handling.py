"""Offline regression tests for Gemini RPD vs RPM/TPM/503/504 quota handling."""

import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import status
from fastapi.testclient import TestClient
from google.genai.errors import APIError
import httpx
from langchain_core.messages import AIMessage
from langchain_google_genai._common import GoogleGenerativeAIError
from langchain_google_genai.chat_models import _handle_server_error
import pytest

from app.api.v1.endpoints.chat import get_rag_service
from app.core.config import settings
from app.core.dependencies import get_current_owner_id
from app.core.exceptions import AppException
from app.database.indexes import (
    CHAT_MESSAGES_COLLECTION,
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
    extract_safe_embedding_diagnostics,
    is_daily_quota_exhausted,
)
from app.services.indexing_service import index_document
from app.services.rag_service import RagService
from app.services.summary_service import clear_summary_map_checkpoints, summarize_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_google_429(
    *,
    quota_id: str | None = None,
    quota_metric: str | None = None,
    retry_delay: str | None = None,
    retry_after: str | None = None,
    malformed_details: bool = False,
) -> GoogleGenerativeAIError:
    req = httpx.Request(
        "POST",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.6-flash:generateContent",
        headers={"x-goog-api-key": "FAKE-API-KEY-NEVER-LOG"},
    )
    details_list: list[dict] = []
    if quota_id or quota_metric:
        details_list.append(
            {
                "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                "violations": [
                    {
                        **({"quotaMetric": quota_metric} if quota_metric else {}),
                        **({"quotaId": quota_id} if quota_id else {}),
                    }
                ],
            }
        )
    if retry_delay is not None:
        details_list.append(
            {
                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                "retryDelay": retry_delay,
            }
        )

    payload: dict = {
        "error": {
            "code": 429,
            "status": "RESOURCE_EXHAUSTED",
            "message": "Quota exceeded secret=AIzaSyDoNotExposeInLogs",
            "details": "unexpected-string-details" if malformed_details else details_list,
        }
    }
    headers = {"Retry-After": retry_after} if retry_after is not None else {}
    resp = httpx.Response(429, headers=headers, json=payload, request=req)
    try:
        APIError.raise_for_response(resp)
    except APIError as client_err:
        wrapped = GoogleGenerativeAIError("429 RESOURCE_EXHAUSTED")
        wrapped.__cause__ = client_err
        return wrapped
    raise AssertionError("Expected APIError")


class _FixedEmbedder:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]


def _seed_doc(mongo_db: InMemoryAsyncMongoDatabase, tmp_path: Path, owner_id: str = "rpd-user") -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%rpdtest")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "quota_test.pdf",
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
                "content": "Gemini RPD daily quota differs from RPM and TPM transient limits.",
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
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_query_embedding_cache()
    clear_summary_map_checkpoints()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")
    yield
    clear_query_embedding_cache()
    clear_summary_map_checkpoints()


def test_rpd_quota_exhaustion_stops_after_one_attempt_across_chat_summary_and_embeddings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """RPD quota exhaustion stops strictly at attempt 1, preserves 60482s reset info, and returns clear message."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))

    rpd_err = _make_google_429(
        quota_id="GenerateRequestsPerDayPerProjectPerModel-FreeTier",
        quota_metric="generativelanguage.googleapis.com/generate_content_free_tier_requests",
        retry_delay="60482s",
    )
    assert is_daily_quota_exhausted(rpd_err) is True

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="rpd-user")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class RpdFailingChat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise rpd_err

    # 1) Chat stops after strictly 1 attempt with zero backoff sleeps
    chat_client = RpdFailingChat()
    rag = RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=chat_client)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_chat:
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="Check RPD fail-fast",
                    owner_id="rpd-user",
                    document_ids=[doc_id],
                )
            )
    assert chat_client.calls == 1
    assert sleeps == []
    assert exc_chat.value.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert exc_chat.value.code == "chat_daily_quota_exceeded"
    assert (
        exc_chat.value.message
        == "Gemini's daily request quota has been reached. Please try again after the quota resets."
    )
    assert exc_chat.value.details["quota_scope"] == "RPD"
    assert exc_chat.value.details["retry_after_seconds"] == 60482
    assert isinstance(exc_chat.value.details["reset_at"], str)
    datetime.fromisoformat(exc_chat.value.details["reset_at"])
    assert "retry_decision=stop_daily_quota" in caplog.text
    assert "error_category=daily_quota_exceeded" in caplog.text
    assert "AIzaSyDoNotExposeInLogs" not in caplog.text

    # 2) Summary stops after strictly 1 attempt
    sum_client = RpdFailingChat()
    with pytest.raises(AppException) as exc_sum:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="rpd-user",
                chat_client=sum_client,
            )
        )
    assert sum_client.calls == 1
    assert exc_sum.value.code == "chat_daily_quota_exceeded"
    assert exc_sum.value.details["retry_after_seconds"] == 60482

    # 3) Embeddings also stop after strictly 1 attempt on RPD
    embed_rpd_err = _make_google_429(
        quota_id="EmbedContentRequestsPerDayPerProject-FreeTier",
        quota_metric="generativelanguage.googleapis.com/embed_content_free_tier_requests",
        retry_delay="43200s",
    )

    class RpdEmbeddingClient:
        def __init__(self) -> None:
            self.calls = 0

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            self.calls += 1
            raise embed_rpd_err

        def embed_query(self, _text: str) -> list[float]:
            self.calls += 1
            raise embed_rpd_err

    emb_client = RpdEmbeddingClient()
    emb_svc = EmbeddingService(
        document_client=emb_client,
        query_client=emb_client,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    with pytest.raises(AppException) as exc_emb:
        emb_svc.embed_texts(["chunk one"])
    assert emb_client.calls == 1
    assert exc_emb.value.code == "embedding_daily_quota_exceeded"
    assert exc_emb.value.details["retry_after_seconds"] == 43200


def test_rpm_and_tpm_retain_temporary_retry_behavior(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RPM and TPM 429 rate limits retain retry behavior and succeed after brief wait."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))

    rpm_err = _make_google_429(
        quota_id="GenerateRequestsPerMinutePerProjectPerModel-FreeTier",
        quota_metric="generativelanguage.googleapis.com/generate_content_free_tier_requests",
        retry_delay="2s",
    )
    tpm_err = _make_google_429(
        quota_id="GenerateContentInputTokensPerMinutePerModel-FreeTier",
        quota_metric="generativelanguage.googleapis.com/generate_content_free_tier_input_token_count",
        retry_delay="3s",
    )
    assert is_daily_quota_exhausted(rpm_err) is False
    assert is_daily_quota_exhausted(tpm_err) is False

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="rpm-tpm-user")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    for transient_429, expected_sleep in ((rpm_err, 2.0), (tpm_err, 3.0)):
        sleeps.clear()

        class Flaky429Chat:
            def __init__(self, err: Exception) -> None:
                self.err = err
                self.calls = 0

            def invoke(self, _msgs):
                self.calls += 1
                if self.calls == 1:
                    raise self.err
                return AIMessage(
                    content=json.dumps(
                        {
                            "answer": "Recovered from temporary rate limit.",
                            "cited_chunk_ids": [1],
                            "insufficient_context": False,
                        }
                    )
                )

        c = Flaky429Chat(transient_429)
        res = asyncio.run(
            RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=c).answer_question(
                mongo_db=mongo_db,
                question="RPM or TPM recovery?",
                owner_id="rpm-tpm-user",
                document_ids=[doc_id],
            )
        )
        assert c.calls == 2
        assert sleeps == [expected_sleep]
        assert "Recovered from temporary rate limit." in res.answer


def test_503_and_504_retry_behavior_remains_intact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HTTP 503 UNAVAILABLE and fast 504 DEADLINE_EXCEEDED retain retry recovery."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="user-503-504")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    for status_code, rpc_status in ((503, "UNAVAILABLE"), (504, "DEADLINE_EXCEEDED")):
        req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/test")
        resp = httpx.Response(
            status_code,
            json={"error": {"code": status_code, "message": "temporary issue", "status": rpc_status}},
            request=req,
        )
        try:
            APIError.raise_for_response(resp)
        except APIError as sdk_err:
            try:
                _handle_server_error(sdk_err)  # type: ignore[arg-type]
            except Exception as lc_err:
                upstream_err = lc_err

        class RecoverChat:
            def __init__(self, err: Exception) -> None:
                self.err = err
                self.calls = 0

            def invoke(self, _msgs):
                self.calls += 1
                if self.calls == 1:
                    raise self.err
                return AIMessage(
                    content=json.dumps(
                        {
                            "answer": f"Recovered after {status_code}.",
                            "cited_chunk_ids": [1],
                            "insufficient_context": False,
                        }
                    )
                )

        rc = RecoverChat(upstream_err)
        res = asyncio.run(
            RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=rc).answer_question(
                mongo_db=mongo_db,
                question="Retry check?",
                owner_id="user-503-504",
                document_ids=[doc_id],
            )
        )
        assert rc.calls == 2
        assert f"Recovered after {status_code}." in res.answer


def test_missing_or_malformed_quota_metadata_does_not_classify_as_rpd_and_stops_on_oversized_delay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing/malformed 429 metadata is NOT treated as RPD; oversized provider delay respects deadline."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))

    missing_meta_429 = _make_google_429()
    malformed_meta_429 = _make_google_429(malformed_details=True)

    assert is_daily_quota_exhausted(missing_meta_429) is False
    assert is_daily_quota_exhausted(malformed_meta_429) is False
    diag_missing = extract_safe_embedding_diagnostics(missing_meta_429)
    assert diag_missing["quota_scope"] == "unknown"
    assert diag_missing["reset_at"] is None
    assert diag_missing["provider_retry_seconds"] is None

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="unknown-429-user")
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class AlwaysUnknown429Chat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise missing_meta_429

    uc = AlwaysUnknown429Chat()
    with pytest.raises(AppException) as exc_unknown:
        asyncio.run(
            RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=uc).answer_question(
                mongo_db=mongo_db,
                question="Unknown metadata 429 test",
                owner_id="unknown-429-user",
                document_ids=[doc_id],
            )
        )
    # Missing quota metadata retains temporary retry policy (4 attempts) and generic rate-limit code
    assert uc.calls == 4
    assert exc_unknown.value.code == "chat_rate_limited"
    assert exc_unknown.value.details is None

    # Non-RPD 429 with an oversized retryDelay="180s" inside 70s deadline must stop instead of clamping to 12s and sleeping
    sleeps.clear()
    oversized_rpm = _make_google_429(
        quota_id="GenerateRequestsPerMinutePerProject",
        retry_delay="180s",
    )

    class OversizedDelayChat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise oversized_rpm

    oc = OversizedDelayChat()
    with pytest.raises(AppException) as exc_over:
        asyncio.run(
            RagService(similarity_threshold=0.1, embedding_service=embedder, chat_client=oc).answer_question(
                mongo_db=mongo_db,
                question="Oversized RPM delay stops cleanly",
                owner_id="unknown-429-user",
                document_ids=[doc_id],
            )
        )
    assert oc.calls == 1
    assert sleeps == []
    assert exc_over.value.code == "chat_rate_limited"


def test_provider_retry_timestamps_and_chat_endpoint_rpd_payload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HTTP-date Retry-After parses accurately, missing dates stay None, and HTTP endpoint returns details."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)

    http_date_err = _make_google_429(
        quota_id="GenerateRequestsPerDayPerProjectPerModel-FreeTier",
        retry_after="Mon, 28 Dec 2026 08:00:00 GMT",
    )
    diag_date = extract_safe_embedding_diagnostics(http_date_err)
    assert diag_date["quota_scope"] == "RPD"
    assert diag_date["reset_at"] == "2026-12-28T08:00:00+00:00"

    no_ts_rpd_err = _make_google_429(
        quota_id="GenerateRequestsPerDayPerProjectPerModel-FreeTier",
    )
    diag_no_ts = extract_safe_embedding_diagnostics(no_ts_rpd_err)
    assert diag_no_ts["quota_scope"] == "RPD"
    assert diag_no_ts["reset_at"] is None
    assert diag_no_ts["provider_retry_seconds"] is None

    # End-to-end session message endpoint test with RPD failure -> 1 attempt, HTTP 429 JSON, clean rollback
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, owner_id="rpd-endpoint-user")
    session = asyncio.run(create_chat_session(mongo_db=mongo_db, owner_id="rpd-endpoint-user"))
    embedder = EmbeddingService(
        query_client=_FixedEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    class RpdEndpointChat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise http_date_err

    ec = RpdEndpointChat()
    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: mongo_db
    app.dependency_overrides[get_current_owner_id] = lambda: "rpd-endpoint-user"
    app.dependency_overrides[get_rag_service] = lambda: RagService(
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=ec,
    )
    try:
        with TestClient(app) as client:
            resp = client.post(
                f"/api/v1/chat/sessions/{session.id}/messages",
                json={"question": "Does RPD return reset_at cleanly?", "document_ids": [doc_id]},
            )
        assert resp.status_code == 429
        assert ec.calls == 1
        body = resp.json()
        assert body["error"]["code"] == "chat_daily_quota_exceeded"
        assert (
            body["error"]["message"]
            == "Gemini's daily request quota has been reached. Please try again after the quota resets."
        )
        assert body["error"]["details"]["quota_scope"] == "RPD"
        assert body["error"]["details"]["reset_at"] == "2026-12-28T08:00:00+00:00"
        assert len(mongo_db[CHAT_MESSAGES_COLLECTION].docs) == 0
    finally:
        app.dependency_overrides.clear()
