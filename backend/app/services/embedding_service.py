"""Google Gemini embedding service with batching, deduplication, pacing, and Google-directed retries."""

import asyncio
from collections import OrderedDict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import logging
import math
import re
import threading
import time
from typing import Any, Callable, Protocol, Sequence

from fastapi import status
from google.genai.errors import APIError as GoogleAPIError
import httpx
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)
import tenacity.nap
from tenacity.stop import stop_base
from tenacity.wait import wait_base

from app.core.config import settings
from app.core.diagnostics import get_request_id
from app.core.exceptions import AppException, ConfigurationError
from app.services.chunking_service import compute_content_hash


DEFAULT_EMBEDDING_TIMEOUT_SECONDS = 45.0
_SAFE_TOKEN_RE = re.compile(r"[^A-Za-z0-9._:/+-]")
_DURATION_SECONDS_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*s?\s*$", re.IGNORECASE)
_MAX_DIAGNOSTIC_TOKEN_LEN = 160
_PERMANENT_HTTP_STATUS_CODES = frozenset({400, 401, 403, 404, 422})
_QUERY_CACHE_MAX_SIZE = 128
_QUERY_CACHE_TTL_SECONDS = 300.0

logger = logging.getLogger(__name__)

_QUERY_CACHE_LOCK = threading.Lock()
_QUERY_EMBEDDING_CACHE: OrderedDict[str, tuple[float, list[float]]] = OrderedDict()


def clear_query_embedding_cache() -> None:
    """Clear the process-local query embedding TTL cache."""
    with _QUERY_CACHE_LOCK:
        _QUERY_EMBEDDING_CACHE.clear()


class EmbeddingClient(Protocol):
    """Protocol implemented by LangChain Gemini embeddings and test doubles."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of document passages."""

    def embed_query(self, text: str) -> list[float]:
        """Embed a single search query."""


class SharedEmbeddingRateLimiter:
    """Thread-safe, process-local request pacer for Gemini embedding HTTP calls.

    Synchronization boundary: ``acquire()`` serializes pacing waits and commits
    ``_last_dispatch_at`` under ``_lock``, releasing ``_lock`` immediately
    before the caller executes the HTTP request. Because the lock is NOT held
    across the HTTP socket round-trip, slow API responses do not stall other
    callers' intervals while concurrent threads cannot overtake delayed waiters
    inside the limiter.

    Guarantee & limitation: guarantees ``>= min_interval_seconds`` between
    adjacent ``acquire()`` exits within one Python process (subject to residual
    microsecond OS scheduling between ``acquire()`` return and ``httpx`` write).
    Multi-worker deployments require an external distributed coordinator (e.g., Redis).
    """

    def __init__(
        self,
        min_interval_seconds: float | None = None,
        clock: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._last_dispatch_at: float | None = None
        self._fixed_interval = min_interval_seconds
        self._clock: Callable[[], float] = clock or time.monotonic
        self._sleep: Callable[[float], None] = sleep_fn or time.sleep

    def get_min_interval_seconds(self) -> float:
        """Return the active minimum spacing interval in seconds."""
        if self._fixed_interval is not None:
            return max(0.0, float(self._fixed_interval))
        return max(0.0, float(settings.EMBEDDING_MIN_REQUEST_INTERVAL_SECONDS))

    def reset(self) -> None:
        """Clear recorded dispatch timing state (primarily for isolated tests)."""
        with self._lock:
            self._last_dispatch_at = None

    def acquire(self) -> float:
        """Wait for spacing under lock and commit dispatch time before releasing for HTTP I/O."""
        with self._lock:
            interval = self.get_min_interval_seconds()
            waited = 0.0
            if interval > 0.0 and self._last_dispatch_at is not None:
                remaining = (self._last_dispatch_at + interval) - self._clock()
                if remaining > 0.0:
                    self._sleep(remaining)
                    waited = remaining
            self._last_dispatch_at = self._clock()
            return waited

    async def acquire_async(self) -> float:
        """Asynchronously pace dispatch without holding threading.Lock across asyncio.sleep."""
        waited = 0.0
        while True:
            wait_for = 0.0
            with self._lock:
                interval = self.get_min_interval_seconds()
                if interval <= 0.0 or self._last_dispatch_at is None:
                    self._last_dispatch_at = self._clock()
                    return waited
                remaining = (self._last_dispatch_at + interval) - self._clock()
                if remaining <= 0.0:
                    self._last_dispatch_at = self._clock()
                    return waited
                wait_for = remaining
            await asyncio.sleep(wait_for)
            waited += wait_for


_SHARED_EMBEDDING_RATE_LIMITER = SharedEmbeddingRateLimiter()


def get_shared_embedding_rate_limiter() -> SharedEmbeddingRateLimiter:
    """Return the process-wide shared embedding request rate limiter."""
    return _SHARED_EMBEDDING_RATE_LIMITER


class GoogleDirectedRetryWait(wait_base):
    """Respect Google RetryInfo.retryDelay or Retry-After; fall back to bounded jitter."""

    def __init__(self, max_wait_seconds: float | None = None) -> None:
        self._fixed_max_wait = max_wait_seconds

    def get_max_wait_seconds(self) -> float:
        """Return bounded maximum wait per retry attempt."""
        configured = (
            self._fixed_max_wait
            if self._fixed_max_wait is not None
            else settings.EMBEDDING_MAX_RETRY_WAIT_SECONDS
        )
        return max(1.0, float(configured))

    def resolve_wait_with_source(self, retry_state: RetryCallState) -> tuple[float, str]:
        """Compute bounded retry sleep duration and its decision source."""
        max_wait = self.get_max_wait_seconds()
        exc = retry_state.outcome.exception() if retry_state.outcome is not None else None
        if exc is not None:
            diag = extract_safe_embedding_diagnostics(exc)
            google_delay = _parse_retry_delay_seconds(diag.get("retry_delay"))
            if google_delay is not None and google_delay > 0.0:
                bounded = min(google_delay, max_wait)
                return bounded, "google_retry_delay"

            retry_after_secs = diag.get("retry_after_seconds")
            if isinstance(retry_after_secs, (int, float)) and retry_after_secs > 0.0:
                bounded = min(float(retry_after_secs), max_wait)
                return bounded, "retry_after_header"

        fallback = wait_exponential_jitter(
            initial=1.0,
            max=max_wait,
            exp_base=2,
            jitter=1.0,
        )(retry_state)
        bounded_fallback = min(max(0.0, float(fallback)), max_wait)
        return bounded_fallback, "exponential_jitter"

    def __call__(self, retry_state: RetryCallState) -> float:
        wait_seconds, _source = self.resolve_wait_with_source(retry_state)
        return wait_seconds


def _exception_chain_has_timeout(exc: BaseException) -> bool:
    """Return True if exc or its cause/context chain represents an upstream timeout."""
    timeout_markers = ("timeout", "timed out", "deadline_exceeded", "deadline exceeded", "408", "504")
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen and len(seen) < 10:
        seen.add(id(current))
        if isinstance(current, (TimeoutError, httpx.TimeoutException)):
            return True
        code = getattr(current, "code", None)
        if isinstance(code, int) and code in (408, 504):
            return True
        rpc_status = str(getattr(current, "status", "") or "").upper()
        if rpc_status == "DEADLINE_EXCEEDED":
            return True
        msg = str(current).lower()
        if any(marker in msg for marker in timeout_markers):
            return True
        current = current.__cause__ if current.__cause__ is not None else current.__context__
    return False


class _StopWhenDeadlineInsufficient(stop_base):
    """Stop retrying immediately when wait + next attempt would breach request deadline."""

    def __init__(
        self,
        deadline_at: float,
        wait_strategy: GoogleDirectedRetryWait,
        min_call_budget_seconds: float = 4.0,
    ) -> None:
        self._deadline_at = deadline_at
        self._wait_strategy = wait_strategy
        self._min_call_budget = min_call_budget_seconds

    def __call__(self, retry_state: RetryCallState) -> bool:
        remaining = self._deadline_at - time.monotonic()
        wait_seconds, _source = self._wait_strategy.resolve_wait_with_source(retry_state)
        return (wait_seconds + self._min_call_budget) >= remaining


def _is_transient_api_error(exc: BaseException) -> bool:
    """Detect rate-limit (429 / quota) or transient network/server errors worth retrying."""
    # Never retry permanent HTTP client failures detected via SDK exception codes
    current: BaseException | None = exc
    seen: set[int] = set()
    has_transport_failure = False
    while current is not None and id(current) not in seen and len(seen) < 10:
        seen.add(id(current))
        code = getattr(current, "code", None)
        if isinstance(code, int) and code in _PERMANENT_HTTP_STATUS_CODES:
            return False
        if isinstance(current, (TimeoutError, ConnectionError, httpx.TimeoutException, httpx.NetworkError)):
            has_transport_failure = True
        current = current.__cause__ if current.__cause__ is not None else current.__context__

    if has_transport_failure:
        return True

    text = str(exc).lower()
    permanent_markers = (
        "400",
        "401",
        "403",
        "404",
        "permission_denied",
        "api key not valid",
        "invalid_argument",
        "unauthenticated",
    )
    if any(marker in text for marker in permanent_markers):
        return False

    transient_markers = (
        "429",
        "rate limit",
        "resource_exhausted",
        "quota",
        "temporarily unavailable",
        "503",
        "502",
        "500",
        "504",
        "408",
        "timeout",
        "timed out",
        "deadline_exceeded",
        "connection reset",
    )
    return _exception_chain_has_timeout(exc) or any(
        marker in text for marker in transient_markers
    )


def _sanitize_meta_token(value: Any, max_len: int = _MAX_DIAGNOSTIC_TOKEN_LEN) -> str | None:
    """Keep strictly safe identifier/timing characters; never pass raw text or secrets."""
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (str, int, float)):
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    sanitized = _SAFE_TOKEN_RE.sub("_", cleaned)
    return sanitized[:max_len]


def _parse_retry_after_raw(retry_after_raw: str) -> float | None:
    """Parse HTTP Retry-After header value (seconds or HTTP-date) into non-negative seconds."""
    if not retry_after_raw:
        return None
    match = _DURATION_SECONDS_RE.match(retry_after_raw)
    if match:
        seconds = float(match.group(1))
        return seconds if math.isfinite(seconds) and seconds >= 0.0 else None
    try:
        parsed_dt = parsedate_to_datetime(retry_after_raw)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed_dt.tzinfo is None:
        parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
    delta = (parsed_dt - datetime.now(timezone.utc)).total_seconds()
    return max(0.0, delta) if math.isfinite(delta) else None


def _parse_retry_delay_seconds(raw_value: Any) -> float | None:
    """Safely parse Google Duration ('47s') or numeric Retry-After string into non-negative seconds."""
    if raw_value is None or isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, (int, float)):
        val = float(raw_value)
        return val if math.isfinite(val) and val >= 0.0 else None
    if not isinstance(raw_value, str):
        return None
    match = _DURATION_SECONDS_RE.match(raw_value)
    if not match:
        return None
    seconds = float(match.group(1))
    return seconds if math.isfinite(seconds) and seconds >= 0.0 else None


def _extract_retry_after_seconds(response: Any) -> tuple[str | None, float | None]:
    """Read only the Retry-After header case-insensitively and parse into sanitized token + seconds."""
    headers = getattr(response, "headers", None)
    if headers is None:
        return None, None
    try:
        raw = headers.get("retry-after")
        if raw is None and hasattr(headers, "items"):
            for key, val in headers.items():
                if isinstance(key, str) and key.lower() == "retry-after":
                    raw = val
                    break
        if raw is None:
            return None, None
        raw_str = str(raw).strip()
        if not raw_str:
            return None, None
        return _sanitize_meta_token(raw_str, max_len=64), _parse_retry_after_raw(raw_str)
    except Exception:
        return None, None


def _classify_quota_scope(
    quota_ids: list[str],
    quota_metrics: list[str],
    http_status: int | None,
) -> str:
    """Distinguish RPM, TPM, RPD, or other quota scope from whitelisted Google identifiers."""
    if not quota_ids and not quota_metrics:
        return "unknown" if http_status == status.HTTP_429_TOO_MANY_REQUESTS else "none"

    combined = " ".join([*quota_ids, *quota_metrics]).lower()
    is_minute = "perminute" in combined or "per_minute" in combined or "/min" in combined
    is_day = (
        "perday" in combined
        or "per_day" in combined
        or "/day" in combined
        or "daily" in combined
    )
    is_token = "token" in combined
    is_request = "request" in combined or "embed_content" in combined

    if is_minute and is_token:
        return "TPM"
    if is_minute and is_request:
        return "RPM"
    if is_day:
        return "RPD"
    return "other"


def extract_safe_embedding_diagnostics(
    exc: BaseException,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract only whitelisted quota/status metadata from exception and cause chain.

    Never reads raw HTTP response bodies, API keys, URIs, auth headers, chunk text,
    user identifiers, or Google's free-form error message.
    """
    chain_classes: list[str] = []
    seen_ids: set[int] = set()
    google_err: BaseException | None = None

    current: BaseException | None = exc
    while current is not None and id(current) not in seen_ids and len(chain_classes) < 10:
        seen_ids.add(id(current))
        chain_classes.append(type(current).__name__)
        if google_err is None and (
            isinstance(current, GoogleAPIError)
            or hasattr(current, "details")
            or (hasattr(current, "code") and hasattr(current, "status"))
        ):
            google_err = current
        current = current.__cause__ if current.__cause__ is not None else current.__context__

    http_status: int | None = None
    rpc_status: str | None = None
    quota_metrics: list[str] = []
    quota_ids: list[str] = []
    retry_delay: str | None = None
    retry_after: str | None = None
    retry_after_seconds: float | None = None

    if google_err is not None:
        raw_code = getattr(google_err, "code", None)
        if isinstance(raw_code, int) and not isinstance(raw_code, bool):
            http_status = raw_code
        else:
            resp_code = getattr(getattr(google_err, "response", None), "status_code", None)
            if isinstance(resp_code, int) and not isinstance(resp_code, bool):
                http_status = resp_code

        rpc_status = _sanitize_meta_token(getattr(google_err, "status", None), max_len=64)
        retry_after, retry_after_seconds = _extract_retry_after_seconds(
            getattr(google_err, "response", None)
        )

        details_obj = getattr(google_err, "details", None)
        if isinstance(details_obj, dict):
            error_block = details_obj.get("error")
            error_dict = error_block if isinstance(error_block, dict) else details_obj

            if http_status is None:
                err_code = error_dict.get("code")
                if isinstance(err_code, int) and not isinstance(err_code, bool):
                    http_status = err_code
            if rpc_status is None:
                rpc_status = _sanitize_meta_token(error_dict.get("status"), max_len=64)

            detail_entries = error_dict.get("details")
            if isinstance(detail_entries, list):
                for entry in detail_entries[:20]:
                    if not isinstance(entry, dict):
                        continue
                    if retry_delay is None and "retryDelay" in entry:
                        retry_delay = _sanitize_meta_token(entry.get("retryDelay"), max_len=64)
                    violations = entry.get("violations")
                    if isinstance(violations, list):
                        for violation in violations[:10]:
                            if not isinstance(violation, dict):
                                continue
                            metric = _sanitize_meta_token(violation.get("quotaMetric"))
                            qid = _sanitize_meta_token(violation.get("quotaId"))
                            if metric and metric not in quota_metrics:
                                quota_metrics.append(metric)
                            if qid and qid not in quota_ids:
                                quota_ids.append(qid)

    ctx = context or {}
    return {
        "operation": _sanitize_meta_token(ctx.get("operation"), max_len=32) or "unknown",
        "model": _sanitize_meta_token(ctx.get("model"), max_len=80) or "unknown",
        "http_status": http_status,
        "rpc_status": rpc_status,
        "quota_scope": _classify_quota_scope(quota_ids, quota_metrics, http_status),
        "quota_metrics": quota_metrics,
        "quota_ids": quota_ids,
        "retry_delay": retry_delay,
        "retry_after": retry_after,
        "retry_after_seconds": retry_after_seconds,
        "exception_chain": "->".join(chain_classes) if chain_classes else type(exc).__name__,
        "batch_index": ctx.get("batch_index"),
        "batch_count": ctx.get("batch_count"),
        "batch_text_count": ctx.get("batch_text_count"),
    }


def _classify_embedding_error(
    exc: BaseException,
    context: dict[str, Any] | None = None,
) -> AppException:
    """Convert raw Gemini SDK/network errors into safe, actionable AppExceptions."""
    diag = extract_safe_embedding_diagnostics(exc, context=context)
    http_code = diag.get("http_status")
    rpc_status = (diag.get("rpc_status") or "").upper()
    msg = str(exc).lower()

    if (
        http_code == status.HTTP_429_TOO_MANY_REQUESTS
        or rpc_status == "RESOURCE_EXHAUSTED"
        or "429" in msg
        or "rate limit" in msg
        or "resource_exhausted" in msg
        or "quota" in msg
    ):
        classified = AppException(
            message="Gemini embedding API rate limit or quota exceeded. Please retry shortly.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="embedding_rate_limited",
        )
    elif (
        http_code in (401, 403)
        or rpc_status in ("UNAUTHENTICATED", "PERMISSION_DENIED")
        or "api key" in msg
        or "401" in msg
        or "403" in msg
        or "permission_denied" in msg
        or "unauthenticated" in msg
    ):
        classified = AppException(
            message="Gemini API authentication failed. Verify GEMINI_API_KEY in backend/.env.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="embedding_auth_failed",
        )
    elif _exception_chain_has_timeout(exc):
        classified = AppException(
            message="The Gemini embedding request timed out. Please try again.",
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            code="embedding_timeout",
        )
    elif (
        http_code in (400, 404)
        or rpc_status in ("INVALID_ARGUMENT", "NOT_FOUND")
        or "400" in msg
        or "404" in msg
        or "invalid_argument" in msg
    ):
        classified = AppException(
            message="Gemini embedding request rejected due to invalid configuration or model.",
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="embedding_invalid_request",
        )
    else:
        classified = AppException(
            message="Failed to generate embeddings from Gemini API.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="embedding_service_error",
        )

    try:
        ctx = context or {}
        req_id = _sanitize_meta_token(ctx.get("request_id"), max_len=64) or get_request_id()
        stage = _sanitize_meta_token(ctx.get("stage"), max_len=32) or "embedding"
        duration_ms = ctx.get("duration_ms")
        logger.warning(
            "gemini_embedding_failed request_id=%s stage=%s operation=%s model=%s app_code=%s "
            "http_status=%s rpc_status=%s quota_scope=%s quota_metric=%s quota_id=%s "
            "retry_delay=%s retry_after=%s exception_chain=%s duration_ms=%s "
            "batch_index=%s batch_count=%s batch_text_count=%s",
            req_id,
            stage,
            diag["operation"],
            diag["model"],
            classified.code,
            diag["http_status"] if diag["http_status"] is not None else "unknown",
            diag["rpc_status"] or "unknown",
            diag["quota_scope"],
            ",".join(diag["quota_metrics"]) if diag["quota_metrics"] else "none",
            ",".join(diag["quota_ids"]) if diag["quota_ids"] else "none",
            diag["retry_delay"] or "none",
            diag["retry_after"] or "none",
            diag["exception_chain"],
            f"{float(duration_ms):.1f}" if isinstance(duration_ms, (int, float)) else "unknown",
            diag["batch_index"] if diag["batch_index"] is not None else "unknown",
            diag["batch_count"] if diag["batch_count"] is not None else "unknown",
            diag["batch_text_count"] if diag["batch_text_count"] is not None else "unknown",
        )
    except Exception:
        # Never allow diagnostic logging failures to alter exception classification.
        pass

    return classified


def create_gemini_embeddings_client(
    model_name: str | None = None,
    task_type: str = "RETRIEVAL_DOCUMENT",
    timeout_seconds: float = DEFAULT_EMBEDDING_TIMEOUT_SECONDS,
) -> GoogleGenerativeAIEmbeddings:
    """Instantiate a configured LangChain GoogleGenerativeAIEmbeddings client."""
    if not settings.is_gemini_configured:
        raise ConfigurationError(
            "GEMINI_API_KEY is not configured. Set a valid key in backend/.env before indexing."
        )

    selected_model = (model_name or settings.GEMINI_EMBEDDING_MODEL).strip()
    return GoogleGenerativeAIEmbeddings(
        model=selected_model,
        api_key=settings.GEMINI_API_KEY,
        task_type=task_type,
        client_args={"timeout": timeout_seconds},
    )


class EmbeddingService:
    """Generates normalized vector embeddings with batching, deduplication, pacing, and retries."""

    def __init__(
        self,
        model_name: str | None = None,
        batch_size: int | None = None,
        document_client: EmbeddingClient | None = None,
        query_client: EmbeddingClient | None = None,
        rate_limiter: SharedEmbeddingRateLimiter | None = None,
        retry_wait: GoogleDirectedRetryWait | None = None,
    ) -> None:
        self.model_name = (model_name or settings.GEMINI_EMBEDDING_MODEL).strip()
        self.batch_size = batch_size or settings.EMBEDDING_BATCH_SIZE
        self._document_client = document_client
        self._query_client = query_client
        self._rate_limiter = (
            rate_limiter
            if rate_limiter is not None
            else get_shared_embedding_rate_limiter()
        )
        self._retry_wait = (
            retry_wait if retry_wait is not None else GoogleDirectedRetryWait()
        )

    def _get_document_client(self) -> EmbeddingClient:
        if self._document_client is None:
            self._document_client = create_gemini_embeddings_client(
                model_name=self.model_name,
                task_type="RETRIEVAL_DOCUMENT",
            )
        return self._document_client

    def _get_query_client(self) -> EmbeddingClient:
        if self._query_client is None:
            self._query_client = create_gemini_embeddings_client(
                model_name=self.model_name,
                task_type="RETRIEVAL_QUERY",
            )
        return self._query_client

    def _run_with_pacing_and_retry(
        self,
        operation: str,
        fn: Callable[[], Any],
        deadline_at: float | None = None,
    ) -> Any:
        """Acquire shared rate limiter per attempt and honor Google-directed retry delays."""
        max_attempts = max(1, int(settings.EMBEDDING_MAX_RETRY_ATTEMPTS))
        req_id = get_request_id()

        def _before_sleep(retry_state: RetryCallState) -> None:
            exc = retry_state.outcome.exception() if retry_state.outcome else None
            diag = (
                extract_safe_embedding_diagnostics(exc, context={"model": self.model_name})
                if exc is not None
                else {"quota_scope": "unknown"}
            )
            wait_seconds, wait_source = self._retry_wait.resolve_wait_with_source(
                retry_state
            )
            logger.info(
                "gemini_embedding_retry_scheduled request_id=%s stage=embedding operation=%s "
                "model=%s attempt=%s max_attempts=%s wait_seconds=%.2f wait_source=%s quota_scope=%s",
                req_id,
                operation,
                self.model_name,
                retry_state.attempt_number,
                max_attempts,
                wait_seconds,
                wait_source,
                diag.get("quota_scope", "unknown"),
            )

        stop_strategy: stop_base = stop_after_attempt(max_attempts)
        if deadline_at is not None:
            stop_strategy = stop_strategy | _StopWhenDeadlineInsufficient(
                deadline_at=deadline_at,
                wait_strategy=self._retry_wait,
                min_call_budget_seconds=4.0,
            )

        retrying = Retrying(
            retry=retry_if_exception(_is_transient_api_error),
            stop=stop_strategy,
            wait=self._retry_wait,
            sleep=tenacity.nap.sleep,
            before_sleep=_before_sleep,
            reraise=True,
        )

        def _paced_attempt() -> Any:
            self._rate_limiter.acquire()
            return fn()

        return retrying(_paced_attempt)

    def _embed_batch_with_retry(self, texts: list[str]) -> list[list[float]]:
        client = self._get_document_client()
        return self._run_with_pacing_and_retry(
            "embed_documents",
            lambda: client.embed_documents(texts),
        )

    def _embed_query_with_retry(
        self,
        query: str,
        deadline_at: float | None = None,
    ) -> list[float]:
        client = self._get_query_client()
        return self._run_with_pacing_and_retry(
            "embed_query",
            lambda: client.embed_query(query),
            deadline_at=deadline_at,
        )

    def _plan_document_batches(
        self,
        unique_missing: list[tuple[str, str]],
    ) -> list[list[tuple[str, str]]]:
        """Partition unique chunks into bounded batches aligned with SDK HTTP request slices."""
        raw_batches: list[list[tuple[str, str]]] = [
            unique_missing[start : start + self.batch_size]
            for start in range(0, len(unique_missing), self.batch_size)
        ]
        client = self._get_document_client()
        prepare_fn = getattr(client, "_prepare_batches", None) or getattr(
            GoogleGenerativeAIEmbeddings, "_prepare_batches", None
        )
        if not isinstance(client, GoogleGenerativeAIEmbeddings) or not callable(prepare_fn):
            return raw_batches

        # Align batch boundaries with GoogleGenerativeAIEmbeddings._prepare_batches so
        # every planned batch produces a single HTTP batchEmbedContents call guarded
        # independently by the shared rate limiter, with safe fallback if signature differs.
        aligned: list[list[tuple[str, str]]] = []
        for batch in raw_batches:
            chunk_texts = [text for _digest, text in batch]
            try:
                sdk_slices = prepare_fn(
                    chunk_texts,
                    batch_size=len(chunk_texts),
                )
            except Exception:
                aligned.append(batch)
                continue

            if not isinstance(sdk_slices, list) or not sdk_slices:
                aligned.append(batch)
                continue

            flattened = [item for sub in sdk_slices if isinstance(sub, list) for item in sub]
            if flattened != chunk_texts:
                aligned.append(batch)
                continue

            cursor = 0
            for sub_texts in sdk_slices:
                sub_len = len(sub_texts)
                aligned.append(batch[cursor : cursor + sub_len])
                cursor += sub_len
        return aligned

    def embed_texts(
        self,
        texts: Sequence[str],
        cached_vectors_by_hash: dict[str, list[float]] | None = None,
    ) -> list[list[float]]:
        """Embed texts in batches while reusing any cached or duplicate chunk vectors."""
        if not texts:
            return []

        hash_cache: dict[str, list[float]] = dict(cached_vectors_by_hash or {})
        hashes = [compute_content_hash(t) for t in texts]

        missing_indices_by_hash: dict[str, str] = {}
        for text, digest in zip(texts, hashes):
            if digest not in hash_cache and digest not in missing_indices_by_hash:
                missing_indices_by_hash[digest] = text

        unique_missing = list(missing_indices_by_hash.items())
        if not unique_missing:
            return [hash_cache[digest] for digest in hashes]

        planned_batches = self._plan_document_batches(unique_missing)
        batch_count = len(planned_batches)
        for batch_idx, batch in enumerate(planned_batches, start=1):
            batch_hashes = [item[0] for item in batch]
            batch_texts = [item[1] for item in batch]
            try:
                vectors = self._embed_batch_with_retry(batch_texts)
            except AppException:
                raise
            except Exception as exc:
                raise _classify_embedding_error(
                    exc,
                    context={
                        "operation": "embed_documents",
                        "model": self.model_name,
                        "batch_index": batch_idx,
                        "batch_count": batch_count,
                        "batch_text_count": len(batch_texts),
                    },
                ) from exc

            if len(vectors) != len(batch_texts):
                raise AppException(
                    message="Embedding provider returned an unexpected vector count.",
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    code="embedding_count_mismatch",
                )

            for digest, vector in zip(batch_hashes, vectors):
                hash_cache[digest] = vector

        return [hash_cache[digest] for digest in hashes]

    def _query_cache_key(self, normalized_query: str) -> str:
        client_tag = (
            "default_gemini"
            if self._query_client is None
            else f"custom:{id(self._query_client)}"
        )
        raw = f"{client_tag}|{self.model_name}|{' '.join(normalized_query.split())}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def embed_query(
        self,
        query: str,
        deadline_at: float | None = None,
        use_cache: bool = True,
    ) -> list[float]:
        """Embed a single search query with TTL cache, pacing, and deadline-aware retries."""
        cleaned = query.strip()
        if not cleaned:
            raise AppException(
                message="Search query cannot be empty.",
                status_code=status.HTTP_400_BAD_REQUEST,
                code="empty_query",
            )

        cache_key = self._query_cache_key(cleaned) if use_cache else None
        if cache_key is not None:
            now_ts = time.monotonic()
            with _QUERY_CACHE_LOCK:
                cached_entry = _QUERY_EMBEDDING_CACHE.get(cache_key)
                if cached_entry is not None:
                    cached_at, cached_vec = cached_entry
                    if (now_ts - cached_at) <= _QUERY_CACHE_TTL_SECONDS:
                        _QUERY_EMBEDDING_CACHE.move_to_end(cache_key)
                        return list(cached_vec)
                    _QUERY_EMBEDDING_CACHE.pop(cache_key, None)

        started = time.monotonic()
        try:
            vector = self._embed_query_with_retry(cleaned, deadline_at=deadline_at)
        except AppException:
            raise
        except Exception as exc:
            duration_ms = (time.monotonic() - started) * 1000.0
            raise _classify_embedding_error(
                exc,
                context={
                    "request_id": get_request_id(),
                    "stage": "query_embedding",
                    "operation": "embed_query",
                    "model": self.model_name,
                    "duration_ms": duration_ms,
                    "batch_index": 1,
                    "batch_count": 1,
                    "batch_text_count": 1,
                },
            ) from exc

        if cache_key is not None:
            with _QUERY_CACHE_LOCK:
                _QUERY_EMBEDDING_CACHE[cache_key] = (time.monotonic(), list(vector))
                _QUERY_EMBEDDING_CACHE.move_to_end(cache_key)
                while len(_QUERY_EMBEDDING_CACHE) > _QUERY_CACHE_MAX_SIZE:
                    _QUERY_EMBEDDING_CACHE.popitem(last=False)

        return vector
