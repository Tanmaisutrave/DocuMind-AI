"""Google Gemini embedding service with batching, deduplication, and rate-limit retries."""

from typing import Protocol, Sequence

from fastapi import status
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


def _classify_embedding_error(exc: BaseException) -> AppException:
    """Convert raw Gemini SDK/network errors into safe, actionable AppExceptions."""
    msg = str(exc).lower()
    if "429" in msg or "rate limit" in msg or "resource_exhausted" in msg or "quota" in msg:
        return AppException(
            message="Gemini embedding API rate limit or quota exceeded. Please retry shortly.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="embedding_rate_limited",
        )
    if "api key" in msg or "401" in msg or "403" in msg or "permission_denied" in msg:
        return AppException(
            message="Gemini API authentication failed. Verify GEMINI_API_KEY in backend/.env.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="embedding_auth_failed",
        )
    return AppException(
        message="Failed to generate embeddings from Gemini API.",
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        code="embedding_service_error",
    )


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
        for start in range(0, len(unique_missing), self.batch_size):
            batch = unique_missing[start : start + self.batch_size]
            batch_hashes = [item[0] for item in batch]
            batch_texts = [item[1] for item in batch]
            try:
                vectors = self._embed_batch_with_retry(batch_texts)
            except AppException:
                raise
            except Exception as exc:
                raise _classify_embedding_error(exc) from exc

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
            raise _classify_embedding_error(exc) from exc
