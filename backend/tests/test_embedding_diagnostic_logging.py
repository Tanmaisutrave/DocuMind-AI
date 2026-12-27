"""Offline unit tests for safe Gemini embedding 429 diagnostic logging (P1.3C Step 1)."""

import logging

import httpx
from fastapi import status
from google.genai.errors import APIError
from langchain_google_genai._common import GoogleGenerativeAIError
import pytest

from app.core.exceptions import AppException
from app.services.embedding_service import (
    EmbeddingService,
    extract_safe_embedding_diagnostics,
)


def _raise_wrapped_google_429(
    payload: dict,
    headers: dict[str, str] | None = None,
) -> GoogleGenerativeAIError:
    """Build a realistic LangChain GoogleGenerativeAIError chaining a google-genai ClientError."""
    req = httpx.Request(
        "POST",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:batchEmbedContents",
        headers={
            "x-goog-api-key": "FAKE-GEMINI-API-KEY-DO-NOT-LOG",
            "authorization": "Bearer FAKE-AUTH-TOKEN-SECRET",
        },
    )
    resp = httpx.Response(
        status_code=429,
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
    raise AssertionError("Expected APIError.raise_for_response to raise for HTTP 429")


def test_extracts_http_429_resource_exhausted_quota_and_retry_headers(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Safe diagnostic logging extracts whitelisted 429 metadata and classifies RPM/TPM/RPD."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)

    payload_rpm = {
        "error": {
            "code": 429,
            "status": "RESOURCE_EXHAUSTED",
            "message": "Quota exceeded; raw secret mongodb+srv://user:pass@cluster.example/documind_ai",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {
                            "quotaMetric": "generativelanguage.googleapis.com/embed_content_free_tier_requests",
                            "quotaId": "EmbedContentRequestsPerMinutePerUserPerProject-FreeTier",
                            "quotaDimensions": {"location": "global"},
                        }
                    ],
                },
                {
                    "@type": "type.googleapis.com/google.rpc.RetryInfo",
                    "retryDelay": "17s",
                },
            ],
        }
    }
    wrapped_err = _raise_wrapped_google_429(
        payload_rpm,
        headers={
            "Retry-After": "17",
            "x-goog-api-key": "FAKE-GEMINI-API-KEY-DO-NOT-LOG",
            "set-cookie": "session=supersecretcookie",
        },
    )

    class FailingBatchClient:
        def __init__(self) -> None:
            self.attempts = 0

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            self.attempts += 1
            raise wrapped_err

        def embed_query(self, _text: str) -> list[float]:
            raise wrapped_err

    client = FailingBatchClient()
    service = EmbeddingService(
        model_name="gemini-embedding-001",
        batch_size=2,
        document_client=client,
        query_client=client,
    )

    with caplog.at_level(logging.WARNING, logger="app.services.embedding_service"):
        with pytest.raises(AppException) as exc_info:
            service.embed_texts(
                [
                    "Private PDF sentence alpha containing user SSN 123-45-6789.",
                    "Private PDF sentence beta containing contract amount $99,999.",
                    "Private PDF sentence gamma.",
                ]
            )

    # Preserve exact retry count and generic user-facing AppException contract
    assert client.attempts == 4
    assert exc_info.value.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert exc_info.value.code == "embedding_rate_limited"
    assert (
        exc_info.value.message
        == "Gemini embedding API rate limit or quota exceeded. Please retry shortly."
    )
    assert exc_info.value.details is None

    assert len(caplog.records) == 1
    log_msg = caplog.records[0].getMessage()
    assert "operation=embed_documents" in log_msg
    assert "model=gemini-embedding-001" in log_msg
    assert "app_code=embedding_rate_limited" in log_msg
    assert "http_status=429" in log_msg
    assert "rpc_status=RESOURCE_EXHAUSTED" in log_msg
    assert "quota_scope=RPM" in log_msg
    assert "quota_metric=generativelanguage.googleapis.com/embed_content_free_tier_requests" in log_msg
    assert "quota_id=EmbedContentRequestsPerMinutePerUserPerProject-FreeTier" in log_msg
    assert "retry_delay=17s" in log_msg
    assert "retry_after=17" in log_msg
    assert "exception_chain=GoogleGenerativeAIError->ClientError" in log_msg
    assert "batch_index=1" in log_msg
    assert "batch_count=2" in log_msg
    assert "batch_text_count=2" in log_msg

    # Verify TPM and RPD classification deterministically
    tpm_err = _raise_wrapped_google_429(
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "violations": [
                            {
                                "quotaMetric": "generativelanguage.googleapis.com/embed_content_tokens",
                                "quotaId": "EmbedContentInputTokensPerMinutePerProject-FreeTier",
                            }
                        ]
                    }
                ],
            }
        }
    )
    rpd_err = _raise_wrapped_google_429(
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "violations": [
                            {
                                "quotaMetric": "generativelanguage.googleapis.com/embed_content_free_tier_requests",
                                "quotaId": "EmbedContentRequestsPerDayPerProject-FreeTier",
                            }
                        ]
                    }
                ],
            }
        }
    )
    assert extract_safe_embedding_diagnostics(tpm_err)["quota_scope"] == "TPM"
    assert extract_safe_embedding_diagnostics(rpd_err)["quota_scope"] == "RPD"


def test_handles_missing_or_malformed_google_error_details_without_crashing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Malformed details payloads never break _classify_embedding_error or diagnostic extraction."""

    class MalformedGoogleError(Exception):
        code = 429
        status = "RESOURCE_EXHAUSTED"
        details = ["unexpected", "list", {"violations": "not-a-list"}]
        response = object()

    err = GoogleGenerativeAIError("Error embedding content (RESOURCE_EXHAUSTED): 429")
    err.__cause__ = MalformedGoogleError("429 RESOURCE_EXHAUSTED")

    class MalformedClient:
        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            raise err

        def embed_query(self, _text: str) -> list[float]:
            raise err

    svc = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=MalformedClient(),
        query_client=MalformedClient(),
    )

    with caplog.at_level(logging.WARNING, logger="app.services.embedding_service"):
        with pytest.raises(AppException) as exc_info:
            svc.embed_query("sensitive user search phrase")

    assert exc_info.value.status_code == 429
    assert exc_info.value.code == "embedding_rate_limited"
    log_msg = caplog.records[0].getMessage()
    assert "operation=embed_query" in log_msg
    assert "http_status=429" in log_msg
    assert "quota_scope=unknown" in log_msg
    assert "quota_metric=none" in log_msg
    assert "sensitive user search phrase" not in log_msg


def test_never_logs_api_keys_uris_auth_headers_raw_messages_or_document_text(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Secrets, MongoDB URIs, auth headers, raw error text, and PDF text are excluded from logs."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)

    api_key_secret = "AIzaSyFakeKeyNeverLog987654321"
    mongo_uri_secret = "mongodb+srv://admin:SuperSecretPass@cluster0.example.mongodb.net/documind_ai"
    auth_header_secret = "Bearer eyJfake.jwt.secret"
    pdf_chunk_secret = "CONFIDENTIAL_MERGER_AGREEMENT_CLAUSE_42"

    err = _raise_wrapped_google_429(
        payload={
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "message": f"Denied with key={api_key_secret} uri={mongo_uri_secret} auth={auth_header_secret}",
                "details": [
                    {
                        "violations": [
                            {
                                "quotaMetric": "generativelanguage.googleapis.com/embed_requests",
                                "quotaId": "EmbedRequestsPerMinute",
                            }
                        ]
                    }
                ],
            }
        },
        headers={
            "authorization": auth_header_secret,
            "x-goog-api-key": api_key_secret,
            "retry-after": "12",
        },
    )

    class SecretEchoClient:
        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            raise err

        def embed_query(self, _text: str) -> list[float]:
            raise err

    svc = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=SecretEchoClient(),
        query_client=SecretEchoClient(),
    )

    with caplog.at_level(logging.WARNING, logger="app.services.embedding_service"):
        with pytest.raises(AppException):
            svc.embed_texts([pdf_chunk_secret])

    combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert api_key_secret not in combined_logs
    assert mongo_uri_secret not in combined_logs
    assert "SuperSecretPass" not in combined_logs
    assert auth_header_secret not in combined_logs
    assert pdf_chunk_secret not in combined_logs
    assert "Denied with key=" not in combined_logs


def test_preserves_non_429_classification_and_permanent_error_no_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Permanent auth errors execute once and map to 503 embedding_auth_failed unchanged."""
    class AuthErrorClient:
        def __init__(self) -> None:
            self.attempts = 0

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            self.attempts += 1
            raise RuntimeError("403 PERMISSION_DENIED: API key not valid")

        def embed_query(self, _text: str) -> list[float]:
            self.attempts += 1
            raise RuntimeError("403 PERMISSION_DENIED: API key not valid")

    client = AuthErrorClient()
    svc = EmbeddingService(document_client=client, query_client=client)

    with caplog.at_level(logging.WARNING, logger="app.services.embedding_service"):
        with pytest.raises(AppException) as exc_info:
            svc.embed_texts(["alpha"])

    assert client.attempts == 1
    assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_info.value.code == "embedding_auth_failed"
    assert "app_code=embedding_auth_failed" in caplog.records[0].getMessage()
