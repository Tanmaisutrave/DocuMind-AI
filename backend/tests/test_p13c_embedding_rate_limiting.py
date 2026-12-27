"""Offline deterministic tests for P1.3C Step 2 embedding pacing & Google-directed retries."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import logging
import threading
from uuid import uuid4

from fastapi import status
import httpx
from google.genai.errors import APIError
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_google_genai._common import GoogleGenerativeAIError
from pydantic import ValidationError
import pytest

from app.core.config import Settings, settings
from app.core.exceptions import AppException
from app.database.indexes import DOCUMENT_PAGES_COLLECTION, DOCUMENTS_COLLECTION
from app.services.embedding_service import (
    EmbeddingService,
    GoogleDirectedRetryWait,
    SharedEmbeddingRateLimiter,
    create_gemini_embeddings_client,
    get_shared_embedding_rate_limiter,
)
from app.services.indexing_service import index_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_wrapped_google_error(
    status_code: int,
    payload: dict,
    headers: dict[str, str] | None = None,
) -> GoogleGenerativeAIError:
    req = httpx.Request(
        "POST",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:batchEmbedContents",
        headers={"x-goog-api-key": "FAKE-API-KEY-DO-NOT-LOG"},
    )
    resp = httpx.Response(
        status_code=status_code,
        headers=headers or {},
        json=payload,
        request=req,
    )
    try:
        APIError.raise_for_response(resp)
    except APIError as client_err:
        try:
            raise GoogleGenerativeAIError(
                f"Error embedding content ({client_err.status}): {client_err}"
            ) from client_err
        except GoogleGenerativeAIError as wrapped:
            return wrapped
    raise AssertionError("Expected APIError.raise_for_response to raise")


class _VirtualClock:
    """Thread-safe simulated clock + sleep recorder for deterministic concurrency tests."""

    def __init__(self, start: float = 100.0) -> None:
        self._lock = threading.Lock()
        self.now = start
        self.sleeps: list[float] = []

    def clock(self) -> float:
        with self._lock:
            return self.now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.sleeps.append(seconds)
            self.now += seconds


def test_p13c_settings_defaults_and_bounds() -> None:
    """New embedding pacing and bounded retry settings validate cleanly."""
    cfg = Settings()
    assert cfg.EMBEDDING_MIN_REQUEST_INTERVAL_SECONDS == 1.0
    assert cfg.EMBEDDING_MAX_RETRY_WAIT_SECONDS == 60.0
    assert cfg.EMBEDDING_MAX_RETRY_ATTEMPTS == 4

    for bad_interval in (-0.1, 120.0):
        with pytest.raises(ValidationError):
            Settings(EMBEDDING_MIN_REQUEST_INTERVAL_SECONDS=bad_interval)
    for bad_wait in (0.5, 300.0):
        with pytest.raises(ValidationError):
            Settings(EMBEDDING_MAX_RETRY_WAIT_SECONDS=bad_wait)
    for bad_attempts in (0, 20):
        with pytest.raises(ValidationError):
            Settings(EMBEDDING_MAX_RETRY_ATTEMPTS=bad_attempts)


def test_shared_limiter_singleton_enforces_spacing_across_concurrent_docs_and_queries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two concurrent document embeddings and query embeddings share one process-wide limiter."""
    limiter = get_shared_embedding_rate_limiter()
    limiter.reset()

    vclock = _VirtualClock(start=1000.0)
    monkeypatch.setattr(settings, "EMBEDDING_MIN_REQUEST_INTERVAL_SECONDS", 1.0)
    monkeypatch.setattr(limiter, "_clock", vclock.clock)
    monkeypatch.setattr(limiter, "_sleep", vclock.sleep)

    try:
        call_starts: list[tuple[str, float]] = []
        record_lock = threading.Lock()

        class TrackingClient:
            def __init__(self, label: str) -> None:
                self.label = label

            def embed_documents(self, texts: list[str]) -> list[list[float]]:
                with record_lock:
                    call_starts.append((self.label, vclock.clock()))
                return [[0.5, 0.5] for _ in texts]

            def embed_query(self, _text: str) -> list[float]:
                with record_lock:
                    call_starts.append((self.label, vclock.clock()))
                return [0.5, 0.5]

        # Distinct EmbeddingService instances must automatically use the same shared limiter
        svc_a = EmbeddingService(batch_size=1, document_client=TrackingClient("docA"))
        svc_b = EmbeddingService(batch_size=1, document_client=TrackingClient("docB"))
        svc_q = EmbeddingService(query_client=TrackingClient("query"))

        assert svc_a._rate_limiter is limiter
        assert svc_b._rate_limiter is limiter
        assert svc_q._rate_limiter is limiter

        with ThreadPoolExecutor(max_workers=3) as pool:
            f1 = pool.submit(svc_a.embed_texts, ["doc-a-chunk-1", "doc-a-chunk-2"])
            f2 = pool.submit(svc_b.embed_texts, ["doc-b-chunk-1", "doc-b-chunk-2"])
            f3 = pool.submit(svc_q.embed_query, "shared limiter query")
            assert len(f1.result()) == 2
            assert len(f2.result()) == 2
            assert f3.result() == [0.5, 0.5]

        assert len(call_starts) == 5
        sorted_times = sorted(ts for _lbl, ts in call_starts)
        intervals = [b - a for a, b in zip(sorted_times, sorted_times[1:])]
        assert all(gap >= 1.0 - 1e-9 for gap in intervals)
    finally:
        limiter.reset()


def test_google_retry_info_47s_and_retry_after_header_are_respected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RetryInfo retryDelay='47s' and Retry-After header drive wait duration cleanly."""
    recorded_waits: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: recorded_waits.append(float(s)))
    monkeypatch.setattr(settings, "EMBEDDING_MAX_RETRY_WAIT_SECONDS", 60.0)
    monkeypatch.setattr(settings, "EMBEDDING_MAX_RETRY_ATTEMPTS", 4)

    vclock = _VirtualClock(start=50.0)
    limiter = SharedEmbeddingRateLimiter(
        min_interval_seconds=1.0,
        clock=vclock.clock,
        sleep_fn=vclock.sleep,
    )

    # 1) RetryInfo retryDelay="47s" (like real Gemini 429 diagnostic capture)
    err_47s = _make_wrapped_google_error(
        429,
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "violations": [
                            {
                                "quotaMetric": "generativelanguage.googleapis.com/embed_content_free_tier_requests",
                                "quotaId": "EmbedContentRequestsPerMinutePerUserPerProjectPerModel-FreeTier",
                            }
                        ]
                    },
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "47s"},
                ],
            }
        },
    )

    class Flaky47sClient:
        def __init__(self) -> None:
            self.attempts = 0

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            self.attempts += 1
            if self.attempts == 1:
                raise err_47s
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, _text: str) -> list[float]:
            raise err_47s

    client_47 = Flaky47sClient()
    svc_47 = EmbeddingService(
        document_client=client_47,
        rate_limiter=limiter,
    )
    vectors = svc_47.embed_texts(["chunk needing 47s backoff"])
    assert vectors == [[1.0, 0.0]]
    assert client_47.attempts == 2
    assert recorded_waits == [47.0]
    # Both initial request + retry passed through the shared limiter (1.0s interval)
    assert len(vclock.sleeps) == 1 and vclock.sleeps[0] == 1.0

    # 2) HTTP Retry-After header when RetryInfo.retryDelay is absent
    recorded_waits.clear()
    err_header = _make_wrapped_google_error(
        429,
        {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": []}},
        headers={"Retry-After": "23"},
    )

    class FlakyHeaderClient:
        def __init__(self) -> None:
            self.attempts = 0

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            raise err_header

        def embed_query(self, _text: str) -> list[float]:
            self.attempts += 1
            if self.attempts == 1:
                raise err_header
            return [0.0, 1.0]

    svc_hdr = EmbeddingService(
        query_client=FlakyHeaderClient(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    assert svc_hdr.embed_query("header retry test") == [0.0, 1.0]
    assert recorded_waits == [23.0]


def test_invalid_retry_metadata_fallback_and_max_wait_capping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing/invalid retry metadata falls back to bounded jitter; huge delays cap at max_wait."""
    recorded_waits: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: recorded_waits.append(float(s)))
    monkeypatch.setattr(settings, "EMBEDDING_MAX_RETRY_ATTEMPTS", 4)

    # A) Invalid retryDelay="not-a-duration" uses bounded exponential fallback <= max_wait
    monkeypatch.setattr(settings, "EMBEDDING_MAX_RETRY_WAIT_SECONDS", 12.0)
    err_invalid = _make_wrapped_google_error(
        429,
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [{"retryDelay": "invalid-garbage"}],
            }
        },
        headers={"Retry-After": "not-a-date-or-number"},
    )

    class ExhaustedInvalidClient:
        def __init__(self) -> None:
            self.attempts = 0

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            self.attempts += 1
            raise err_invalid

        def embed_query(self, _text: str) -> list[float]:
            raise err_invalid

    svc_invalid = EmbeddingService(
        document_client=ExhaustedInvalidClient(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
        retry_wait=GoogleDirectedRetryWait(),
    )
    with pytest.raises(AppException) as exc_info:
        svc_invalid.embed_texts(["fallback test"])
    assert exc_info.value.status_code == 429
    assert len(recorded_waits) == 3  # 4 attempts -> 3 sleeps
    assert all(0.0 < w <= 12.0 for w in recorded_waits)

    # B) Oversized Google retryDelay="180s" is capped strictly at configured max_wait=30.0
    recorded_waits.clear()
    monkeypatch.setattr(settings, "EMBEDDING_MAX_RETRY_WAIT_SECONDS", 30.0)
    err_huge = _make_wrapped_google_error(
        429,
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [{"retryDelay": "180s"}],
            }
        },
    )

    class FlakyHugeDelayClient:
        def __init__(self) -> None:
            self.attempts = 0

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            self.attempts += 1
            if self.attempts == 1:
                raise err_huge
            return [[1.0] for _ in texts]

        def embed_query(self, _text: str) -> list[float]:
            raise err_huge

    svc_huge = EmbeddingService(
        document_client=FlakyHugeDelayClient(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    assert svc_huge.embed_texts(["capped delay"]) == [[1.0]]
    assert recorded_waits == [30.0]


def test_permanent_errors_never_retry_and_preserves_sanitized_logs_and_mongo_failure(
    caplog: pytest.LogCaptureFixture,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Permanent 4xx errors do not retry; 429 still records safe MongoDB failure and sanitized logs."""
    recorded_waits: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: recorded_waits.append(float(s)))
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    # 1) Permanent ClientError(403) executes strictly 1 time even if Retry-After is present
    perm_err = _make_wrapped_google_error(
        403,
        {
            "error": {
                "code": 403,
                "status": "PERMISSION_DENIED",
                "message": "API key expired secret=AIzaSyFakeShouldNeverLeak",
            }
        },
        headers={"Retry-After": "10", "x-goog-api-key": "AIzaSyFakeShouldNeverLeak"},
    )

    class PermClient:
        def __init__(self) -> None:
            self.attempts = 0

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            self.attempts += 1
            raise perm_err

        def embed_query(self, _text: str) -> list[float]:
            self.attempts += 1
            raise perm_err

    perm_client = PermClient()
    perm_svc = EmbeddingService(
        document_client=perm_client,
        query_client=perm_client,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    with pytest.raises(AppException) as perm_exc:
        perm_svc.embed_texts(["alpha"])
    assert perm_client.attempts == 1
    assert recorded_waits == []
    assert perm_exc.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert perm_exc.value.code == "embedding_auth_failed"

    # 2) Persistent 429 through index_document -> MongoDB records safe error_message & logs stay sanitized
    fake_mongo = InMemoryAsyncMongoDatabase()
    doc_id = str(uuid4())
    now = datetime.now(timezone.utc)
    asyncio.run(
        fake_mongo[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": "owner-p13c",
                "original_filename": "secret_doc.pdf",
                "stored_filename": f"{doc_id}.pdf",
                "file_path": f"{doc_id}.pdf",
                "mime_type": "application/pdf",
                "file_size": 100,
                "page_count": 1,
                "extracted_char_count": 40,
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
        fake_mongo[DOCUMENT_PAGES_COLLECTION].insert_one(
            {
                "_id": str(uuid4()),
                "document_id": doc_id,
                "owner_id": "owner-p13c",
                "page_number": 1,
                "content": "PRIVATE_DOCUMENT_TEXT_NEVER_LOG_ME",
                "char_count": 34,
            }
        )
    )

    err_429 = _make_wrapped_google_error(
        429,
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "message": "LeakCheck AIzaSyFakeKey mongodb+srv://u:p@cluster/db",
                "details": [
                    {
                        "violations": [
                            {
                                "quotaMetric": "generativelanguage.googleapis.com/embed_content_free_tier_requests",
                                "quotaId": "EmbedContentRequestsPerMinutePerUserPerProjectPerModel-FreeTier",
                            }
                        ]
                    },
                    {"retryDelay": "47s"},
                ],
            }
        },
        headers={"authorization": "Bearer SUPER_SECRET_JWT"},
    )

    class Always429Client:
        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            raise err_429

        def embed_query(self, _text: str) -> list[float]:
            raise err_429

    rate_svc = EmbeddingService(
        document_client=Always429Client(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    with caplog.at_level(logging.WARNING, logger="app.services.embedding_service"):
        with pytest.raises(AppException) as idx_exc:
            asyncio.run(
                index_document(
                    mongo_db=fake_mongo,
                    document_id=doc_id,
                    owner_id="owner-p13c",
                    embedding_service=rate_svc,
                )
            )

    assert idx_exc.value.status_code == 429
    assert (
        idx_exc.value.message
        == "Gemini embedding API rate limit or quota exceeded. Please retry shortly."
    )

    stored_doc = asyncio.run(
        fake_mongo[DOCUMENTS_COLLECTION].find_one({"_id": doc_id, "owner_id": "owner-p13c"})
    )
    assert stored_doc is not None
    assert stored_doc["embedding_status"] == "failed"
    assert stored_doc["error_message"] == idx_exc.value.message

    logs_text = "\n".join(r.getMessage() for r in caplog.records)
    assert "quota_scope=RPM" in logs_text
    assert "retry_delay=47s" in logs_text
    assert "PRIVATE_DOCUMENT_TEXT_NEVER_LOG_ME" not in logs_text
    assert "AIzaSyFakeKey" not in logs_text
    assert "SUPER_SECRET_JWT" not in logs_text
    assert "mongodb+srv://" not in logs_text


def test_sdk_subbatch_planning_aligns_http_requests_with_shared_limiter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GoogleGenerativeAIEmbeddings token sub-batches are each independently paced."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    real_sdk_client = GoogleGenerativeAIEmbeddings(
        model="gemini-embedding-001",
        api_key="fixture-nonreal-gemini-token-012345",
        task_type="RETRIEVAL_DOCUMENT",
    )

    # Create dense word chunks whose _prepare_batches token estimate triggers SDK splitting
    dense_chunk = " ".join(f"word{i}" for i in range(400))
    texts = [f"{dense_chunk} idx{n}" for n in range(30)]
    sdk_slices = GoogleGenerativeAIEmbeddings._prepare_batches(texts, batch_size=len(texts))
    assert len(sdk_slices) >= 2

    vclock = _VirtualClock(start=200.0)
    limiter = SharedEmbeddingRateLimiter(
        min_interval_seconds=1.0,
        clock=vclock.clock,
        sleep_fn=vclock.sleep,
    )
    svc = EmbeddingService(
        batch_size=32,
        document_client=real_sdk_client,
        rate_limiter=limiter,
    )

    dispatched_batches: list[int] = []

    class _FakeResp:
        def __init__(self, count: int) -> None:
            self.embeddings = [type("Emb", (), {"values": [1.0, 0.0]})() for _ in range(count)]

    monkeypatch.setattr(
        real_sdk_client.client.models,
        "embed_content",
        lambda *, model, contents, config: (
            dispatched_batches.append(len(contents)),
            _FakeResp(len(contents)),
        )[1],
    )

    vectors = svc.embed_texts(texts)
    assert len(vectors) == 30
    assert dispatched_batches == [len(s) for s in sdk_slices]
    # N SDK HTTP requests require N-1 pacing sleeps across the shared limiter
    assert len(vclock.sleeps) == len(sdk_slices) - 1
    assert all(s == 1.0 for s in vclock.sleeps)


def test_audit_a_delayed_thread_cannot_reorder_or_violate_dispatch_spacing() -> None:
    """Deliberate delay on one thread cannot let another thread violate pacing or overtake.

    Also verifies the limiter lock is NOT held across the slow HTTP network call itself.
    """
    sim_lock = threading.Lock()
    sim_now = 100.0
    thread_b_can_race = threading.Event()
    thread_b_waiting_on_limiter = threading.Event()
    thread_a_in_http = threading.Event()
    allow_thread_a_http_finish = threading.Event()
    sleeps: list[float] = []
    injected_delay_once = False

    def clock() -> float:
        with sim_lock:
            return sim_now

    def sleep_fn(seconds: float) -> None:
        nonlocal sim_now, injected_delay_once
        should_delay = False
        with sim_lock:
            sleeps.append(seconds)
            if not injected_delay_once and seconds > 0.0:
                injected_delay_once = True
                should_delay = True
            else:
                sim_now += seconds

        if should_delay:
            # Trigger Thread B while Thread A is delayed inside its pacing slot
            thread_b_can_race.set()
            # Give Thread B wall-clock opportunity to enter acquire() and contend for _lock
            threading.Event().wait(0.05)
            with sim_lock:
                # Thread A suffers a +0.5s scheduler overshoot past its 1.0s sleep
                sim_now += seconds + 0.5

    limiter = SharedEmbeddingRateLimiter(
        min_interval_seconds=1.0,
        clock=clock,
        sleep_fn=sleep_fn,
    )

    # Prime initial dispatch at t=100.0
    assert limiter.acquire() == 0.0

    dispatch_times: dict[str, float] = {}
    thread_b_started_before_a_http_done = False

    def worker_a() -> None:
        nonlocal sim_now
        limiter.acquire()
        with sim_lock:
            dispatch_times["A"] = sim_now
        thread_a_in_http.set()
        # Simulate slow network I/O outside limiter lock
        allow_thread_a_http_finish.wait(timeout=2.0)

    def worker_b() -> None:
        nonlocal thread_b_started_before_a_http_done
        thread_b_can_race.wait(timeout=2.0)
        thread_b_waiting_on_limiter.set()
        limiter.acquire()
        with sim_lock:
            dispatch_times["B"] = sim_now
        # Verify Thread B dispatched while Thread A was still blocked in slow HTTP I/O
        if thread_a_in_http.is_set() and not allow_thread_a_http_finish.is_set():
            thread_b_started_before_a_http_done = True
        allow_thread_a_http_finish.set()

    t_a = threading.Thread(target=worker_a)
    t_b = threading.Thread(target=worker_b)
    t_a.start()
    t_b.start()
    t_a.join(timeout=3.0)
    t_b.join(timeout=3.0)

    assert dispatch_times["A"] == 101.5
    assert dispatch_times["B"] == 102.5
    assert dispatch_times["B"] - dispatch_times["A"] >= 1.0 - 1e-9
    assert thread_b_started_before_a_http_done is True


def test_audit_b_sdk_single_attempt_on_429_and_tenacity_sole_retry_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify google-genai client has retry_options=None (1 attempt) and Tenacity owns retries."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    prod_sdk = create_gemini_embeddings_client(task_type="RETRIEVAL_DOCUMENT")
    assert prod_sdk.client._api_client._http_options.retry_options is None
    assert prod_sdk.client._api_client._retry.stop.max_attempt_number == 1
    assert prod_sdk.client._api_client._async_retry.stop.max_attempt_number == 1

    http_hits = 0

    def mock_429_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal http_hits
        http_hits += 1
        return httpx.Response(
            status_code=429,
            headers={"Retry-After": "47"},
            json={
                "error": {
                    "code": 429,
                    "status": "RESOURCE_EXHAUSTED",
                    "message": "Quota exceeded",
                    "details": [
                        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "47s"}
                    ],
                }
            },
        )

    sdk_with_mock_http = GoogleGenerativeAIEmbeddings(
        model="gemini-embedding-001",
        api_key="fixture-nonreal-gemini-token-012345",
        task_type="RETRIEVAL_DOCUMENT",
        client_args={"transport": httpx.MockTransport(mock_429_handler), "timeout": 45.0},
    )

    # 1) Direct SDK call fails after strictly 1 HTTP attempt (no SDK retry on 429)
    with pytest.raises(GoogleGenerativeAIError):
        sdk_with_mock_http.embed_documents(["probe"])
    assert http_hits == 1

    # 2) Through EmbeddingService: Tenacity performs 4 attempts -> 4 HTTP requests & exact 47s waits
    http_hits = 0
    waits: list[float] = []
    acquire_calls = 0
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: waits.append(float(s)))
    monkeypatch.setattr(settings, "EMBEDDING_MAX_RETRY_ATTEMPTS", 4)
    monkeypatch.setattr(settings, "EMBEDDING_MAX_RETRY_WAIT_SECONDS", 60.0)

    limiter = SharedEmbeddingRateLimiter(min_interval_seconds=0.0)
    orig_acquire = limiter.acquire

    def counted_acquire() -> float:
        nonlocal acquire_calls
        acquire_calls += 1
        return orig_acquire()

    monkeypatch.setattr(limiter, "acquire", counted_acquire)

    svc = EmbeddingService(
        batch_size=32,
        document_client=sdk_with_mock_http,
        rate_limiter=limiter,
    )
    with pytest.raises(AppException) as exc_info:
        svc.embed_texts(["probe retry ownership"])

    assert exc_info.value.status_code == 429
    assert http_hits == 4
    assert acquire_calls == 4
    # Exact 47.0s on each retry (never shortened by jitter)
    assert waits == [47.0, 47.0, 47.0]


def test_audit_c_sdk_subbatch_mock_transport_and_prepare_batches_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real HTTP transport confirms 1 HTTP request per paced sub-batch and safe fallback if SDK changes."""
    http_batch_sizes: list[int] = []

    def ok_transport(request: httpx.Request) -> httpx.Response:
        import json as _json

        body = _json.loads(request.content.decode("utf-8"))
        req_items = body.get("requests", [])
        http_batch_sizes.append(len(req_items))
        return httpx.Response(
            status_code=200,
            json={"embeddings": [{"values": [0.6, 0.8]} for _ in req_items]},
        )

    sdk_client = GoogleGenerativeAIEmbeddings(
        model="gemini-embedding-001",
        api_key="fixture-nonreal-gemini-token-012345",
        task_type="RETRIEVAL_DOCUMENT",
        client_args={"transport": httpx.MockTransport(ok_transport), "timeout": 45.0},
    )

    dense_chunk = " ".join(f"tok{i}" for i in range(400))
    texts = [f"{dense_chunk} item{n}" for n in range(30)]
    expected_slices = GoogleGenerativeAIEmbeddings._prepare_batches(texts, batch_size=len(texts))
    assert len(expected_slices) >= 2

    vclock = _VirtualClock(start=300.0)
    limiter = SharedEmbeddingRateLimiter(
        min_interval_seconds=1.0,
        clock=vclock.clock,
        sleep_fn=vclock.sleep,
    )
    svc = EmbeddingService(batch_size=32, document_client=sdk_client, rate_limiter=limiter)
    vectors = svc.embed_texts(texts)

    assert len(vectors) == 30
    assert http_batch_sizes == [len(s) for s in expected_slices]
    assert len(vclock.sleeps) == len(expected_slices) - 1

    # Verify graceful fallback if private _prepare_batches changes or breaks
    monkeypatch.setattr(
        GoogleGenerativeAIEmbeddings,
        "_prepare_batches",
        staticmethod(lambda *_a, **_kw: [["unexpected-mismatch"]]),
    )
    planned_fallback = svc._plan_document_batches([(f"h{i}", f"text{i}") for i in range(5)])
    assert len(planned_fallback) == 1
    assert len(planned_fallback[0]) == 5
