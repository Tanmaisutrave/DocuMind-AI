"""Google Gemini embedding service with batching, deduplication, and rate-limit retries."""

import logging
import re
from typing import Any, Protocol, Sequence

from fastapi import status
from google.genai.errors import APIError as GoogleAPIError
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.core.exceptions import AppException, ConfigurationError
from app.services.chunking_service import compute_content_hash


DEFAULT_EMBEDDING_TIMEOUT_SECONDS = 45.0
_SAFE_TOKEN_RE = re.compile(r"[^A-Za-z0-9._:/+-]")
_MAX_DIAGNOSTIC_TOKEN_LEN = 160

logger = logging.getLogger(__name__)


class EmbeddingClient(Protocol):
    """Protocol implemented by LangChain Gemini embeddings and test doubles."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of document passages."""

    def embed_query(self, text: str) -> list[float]:
        """Embed a single search query."""


def _is_transient_api_error(exc: BaseException) -> bool:
    """Detect rate-limit (429 / quota) or transient network/server errors worth retrying."""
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
        "timeout",
        "timed out",
        "connection reset",
    )
    return isinstance(exc, (TimeoutError, ConnectionError)) or any(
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


def _extract_retry_after_header(response: Any) -> str | None:
    """Read only the Retry-After header case-insensitively without touching other headers."""
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        raw = headers.get("retry-after")
        if raw is None and hasattr(headers, "items"):
            for key, val in headers.items():
                if isinstance(key, str) and key.lower() == "retry-after":
                    raw = val
                    break
        return _sanitize_meta_token(raw, max_len=64)
    except Exception:
        return None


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

    if google_err is not None:
        raw_code = getattr(google_err, "code", None)
        if isinstance(raw_code, int) and not isinstance(raw_code, bool):
            http_status = raw_code
        else:
            resp_code = getattr(getattr(google_err, "response", None), "status_code", None)
            if isinstance(resp_code, int) and not isinstance(resp_code, bool):
                http_status = resp_code

        rpc_status = _sanitize_meta_token(getattr(google_err, "status", None), max_len=64)
        retry_after = _extract_retry_after_header(getattr(google_err, "response", None))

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
    msg = str(exc).lower()
    if "429" in msg or "rate limit" in msg or "resource_exhausted" in msg or "quota" in msg:
        classified = AppException(
            message="Gemini embedding API rate limit or quota exceeded. Please retry shortly.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="embedding_rate_limited",
        )
    elif "api key" in msg or "401" in msg or "403" in msg or "permission_denied" in msg:
        classified = AppException(
            message="Gemini API authentication failed. Verify GEMINI_API_KEY in backend/.env.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="embedding_auth_failed",
        )
    else:
        classified = AppException(
            message="Failed to generate embeddings from Gemini API.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="embedding_service_error",
        )

    try:
        diag = extract_safe_embedding_diagnostics(exc, context=context)
        logger.warning(
            "gemini_embedding_failed operation=%s model=%s app_code=%s "
            "http_status=%s rpc_status=%s quota_scope=%s quota_metric=%s quota_id=%s "
            "retry_delay=%s retry_after=%s exception_chain=%s "
            "batch_index=%s batch_count=%s batch_text_count=%s",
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
    """Generates normalized vector embeddings with batching, deduplication, and retries."""

    def __init__(
        self,
        model_name: str | None = None,
        batch_size: int | None = None,
        document_client: EmbeddingClient | None = None,
        query_client: EmbeddingClient | None = None,
    ) -> None:
        self.model_name = (model_name or settings.GEMINI_EMBEDDING_MODEL).strip()
        self.batch_size = batch_size or settings.EMBEDDING_BATCH_SIZE
        self._document_client = document_client
        self._query_client = query_client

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

    @retry(
        retry=retry_if_exception(_is_transient_api_error),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    def _embed_batch_with_retry(self, texts: list[str]) -> list[list[float]]:
        client = self._get_document_client()
        return client.embed_documents(texts)

    @retry(
        retry=retry_if_exception(_is_transient_api_error),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    def _embed_query_with_retry(self, query: str) -> list[float]:
        client = self._get_query_client()
        return client.embed_query(query)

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
        batch_count = (
            (len(unique_missing) + self.batch_size - 1) // self.batch_size
            if unique_missing
            else 0
        )
        for batch_idx, start in enumerate(range(0, len(unique_missing), self.batch_size), start=1):
            batch = unique_missing[start : start + self.batch_size]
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

    def embed_query(self, query: str) -> list[float]:
        """Embed a single search query with rate-limit retry handling."""
        cleaned = query.strip()
        if not cleaned:
            raise AppException(
                message="Search query cannot be empty.",
                status_code=status.HTTP_400_BAD_REQUEST,
                code="empty_query",
            )
        try:
            return self._embed_query_with_retry(cleaned)
        except AppException:
            raise
        except Exception as exc:
            raise _classify_embedding_error(
                exc,
                context={
                    "operation": "embed_query",
                    "model": self.model_name,
                    "batch_index": 1,
                    "batch_count": 1,
                    "batch_text_count": 1,
                },
            ) from exc
