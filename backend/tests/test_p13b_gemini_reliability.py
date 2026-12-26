"""P1.3B offline unit and regression tests for Gemini client reliability and error visibility."""

import asyncio
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
from uuid import uuid4
import warnings

from fastapi import UploadFile
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
import pytest
from pydantic import ValidationError
from starlette.datastructures import Headers

from app.core.config import Settings, settings
from app.core.exceptions import AppException
from app.database.indexes import DOCUMENT_PAGES_COLLECTION, DOCUMENTS_COLLECTION
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.auth_service import reset_login_rate_limits
from app.services.document_service import upload_and_process_document
from app.services.embedding_service import (
    DEFAULT_EMBEDDING_TIMEOUT_SECONDS,
    EmbeddingService,
    _is_transient_api_error,
    create_gemini_embeddings_client,
)
from app.services.intelligence_utils import get_or_create_chat_client, invoke_gemini_json
from app.services.rag_service import (
    RagService,
    create_gemini_chat_client,
    is_fixed_sampling_model,
)
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase
from tests.test_documents_upload import _build_sample_pdf_bytes


# ---------------------------------------------------------------------------
# Fix A — GEMINI_MAX_OUTPUT_TOKENS configuration & per-service caps
# ---------------------------------------------------------------------------


def test_p13b_max_output_tokens_config_validation_and_defaults() -> None:
    """GEMINI_MAX_OUTPUT_TOKENS defaults to 4096 and validates bounded positive integers."""
    default_cfg = Settings()
    assert default_cfg.GEMINI_MAX_OUTPUT_TOKENS == 4096

    custom_cfg = Settings(GEMINI_MAX_OUTPUT_TOKENS=8192)
    assert custom_cfg.GEMINI_MAX_OUTPUT_TOKENS == 8192

    for invalid in (0, -100, 128, 100000, "not-an-int"):
        with pytest.raises(ValidationError):
            Settings(GEMINI_MAX_OUTPUT_TOKENS=invalid)


def test_p13b_chat_and_intelligence_client_token_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Intelligence uses full GEMINI_MAX_OUTPUT_TOKENS while RAG caps concisely."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")
    monkeypatch.setattr(settings, "GEMINI_MAX_OUTPUT_TOKENS", 4096)

    intel_client, active_model = get_or_create_chat_client()
    assert active_model == "gemini-3.6-flash"
    assert intel_client.max_output_tokens == 4096

    rag_client = RagService()._get_chat_client()
    assert rag_client.max_output_tokens == 2048

    # Respects lower user-configured limit cleanly for both services
    monkeypatch.setattr(settings, "GEMINI_MAX_OUTPUT_TOKENS", 1024)
    assert get_or_create_chat_client()[0].max_output_tokens == 1024
    assert RagService()._get_chat_client().max_output_tokens == 1024


# ---------------------------------------------------------------------------
# Fix B — Single retry owner (SDK max_retries=0 + Tenacity bounded retry)
# ---------------------------------------------------------------------------


def test_p13b_chat_client_disables_stacked_sdk_retries_and_sets_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ChatGoogleGenerativeAI uses max_retries=0 and 45s timeout so Tenacity owns retries."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")

    client = create_gemini_chat_client()
    assert client.max_retries == 0
    assert client.timeout == 45.0


def test_p13b_permanent_errors_never_retry_and_transient_errors_stop_at_4_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Permanent SDK errors execute once; transient errors stop cleanly after 4 Tenacity attempts."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)

    for perm_msg in (
        "401 UNAUTHENTICATED: invalid API key",
        "403 PERMISSION_DENIED",
        "400 INVALID_ARGUMENT: bad request",
        "404 NOT_FOUND: unknown model",
    ):
        err = RuntimeError(perm_msg)
        assert _is_transient_api_error(err) is False

    class CountingClient:
        def __init__(self, exc: Exception) -> None:
            self.exc = exc
            self.count = 0

        def invoke(self, _messages):
            self.count += 1
            raise self.exc

    # 1) Intelligence permanent error -> 1 attempt only
    perm_intel = CountingClient(RuntimeError("403 PERMISSION_DENIED: invalid key"))
    with pytest.raises(AppException) as perm_exc:
        invoke_gemini_json(perm_intel, "sys", "human")
    assert perm_intel.count == 1
    assert perm_exc.value.code == "chat_auth_failed"

    # 2) Intelligence transient 429 error -> exactly 4 attempts then AppException(429)
    trans_intel = CountingClient(RuntimeError("429 RESOURCE_EXHAUSTED: rate limit"))
    with pytest.raises(AppException) as rate_exc:
        invoke_gemini_json(trans_intel, "sys", "human")
    assert trans_intel.count == 4
    assert rate_exc.value.status_code == 429

    # 3) RAG permanent error -> 1 attempt only; transient 503 -> 4 attempts
    rag_perm = CountingClient(RuntimeError("401 API key invalid"))
    with pytest.raises(RuntimeError):
        RagService(chat_client=rag_perm)._invoke_chat_with_retry(["msg"])
    assert rag_perm.count == 1

    rag_trans = CountingClient(RuntimeError("503 temporarily unavailable"))
    with pytest.raises(RuntimeError):
        RagService(chat_client=rag_trans)._invoke_chat_with_retry(["msg"])
    assert rag_trans.count == 4


# ---------------------------------------------------------------------------
# Fix C & Fix D — Embedding timeout (45s) & separate document/query clients
# ---------------------------------------------------------------------------


def test_p13b_embedding_clients_use_45s_timeout_and_separate_task_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Document & query clients stay distinct with RETRIEVAL_DOCUMENT/QUERY and 45s timeout."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")

    assert DEFAULT_EMBEDDING_TIMEOUT_SECONDS == 45.0
    doc_direct = create_gemini_embeddings_client(task_type="RETRIEVAL_DOCUMENT")
    query_direct = create_gemini_embeddings_client(task_type="RETRIEVAL_QUERY")
    assert doc_direct.client._api_client._http_options.client_args == {"timeout": 45.0}
    assert query_direct.client._api_client._http_options.client_args == {"timeout": 45.0}
    assert doc_direct.client._api_client._httpx_client.timeout.read == 45.0
    assert query_direct.client._api_client._httpx_client.timeout.read == 45.0

    # Initialize document client FIRST, then query client SECOND on the same EmbeddingService
    svc = EmbeddingService(model_name="gemini-embedding-001")
    doc_client = svc._get_document_client()
    query_client = svc._get_query_client()

    assert doc_client is not query_client
    assert doc_client.task_type == "RETRIEVAL_DOCUMENT"
    assert query_client.task_type == "RETRIEVAL_QUERY"
    assert doc_client.model == "gemini-embedding-001"
    assert query_client.model == "gemini-embedding-001"
    assert doc_client.client._api_client._http_options.client_args == {"timeout": 45.0}
    assert query_client.client._api_client._http_options.client_args == {"timeout": 45.0}

    # Explicit DI test doubles remain completely independent
    class FakeDocDouble:
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, _text: str) -> list[float]:
            raise AssertionError("Document double should not serve query embeddings")

    class FakeQueryDouble:
        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            raise AssertionError("Query double should not serve document embeddings")

        def embed_query(self, _text: str) -> list[float]:
            return [0.0, 1.0]

    di_svc = EmbeddingService(
        document_client=FakeDocDouble(),
        query_client=FakeQueryDouble(),
    )
    assert di_svc.embed_texts(["alpha"]) == [[1.0, 0.0]]
    assert di_svc.embed_query("alpha") == [0.0, 1.0]


# ---------------------------------------------------------------------------
# Fix E — Fixed-sampling model temperature handling without warnings
# ---------------------------------------------------------------------------


def test_p13b_fixed_sampling_model_skips_temperature_without_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """gemini-3.6-flash avoids custom temperature & emits no UserWarning; 2.5 keeps temperature."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")

    assert is_fixed_sampling_model("gemini-3.6-flash") is True
    assert is_fixed_sampling_model("models/gemini-3.6-flash") is True
    assert is_fixed_sampling_model("gemini-2.5-flash") is False

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fixed_client = create_gemini_chat_client(model_name="gemini-3.6-flash")
        assert fixed_client.temperature is None
        fixed_client._prepare_request([HumanMessage(content="test")])

    fixed_warnings = [
        str(w.message)
        for w in caught
        if "fixed sampling" in str(w.message).lower()
    ]
    assert fixed_warnings == []

    temp_client = create_gemini_chat_client(model_name="gemini-2.5-flash")
    assert temp_client.temperature == 0.1


# ---------------------------------------------------------------------------
# Fix F — Auto-indexing failure visibility on PDF upload
# ---------------------------------------------------------------------------


def test_p13b_auto_index_rate_limit_and_auth_failures_persist_safe_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Upload preserves document with embedding_status='failed' and safe error_message."""
    reset_login_rate_limits()
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-secret-key-never-leak-9988")
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)

    fake_mongo = InMemoryAsyncMongoDatabase()
    pdf_bytes = _build_sample_pdf_bytes(["Confidential auto-index document content."])

    class FailingEmbedClient:
        def __init__(self, err: Exception) -> None:
            self.err = err

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            raise self.err

        def embed_query(self, _text: str) -> list[float]:
            raise self.err

    # 1) 429 Rate Limit during auto-index
    rate_limit_embedder = EmbeddingService(
        document_client=FailingEmbedClient(
            RuntimeError("429 RESOURCE_EXHAUSTED raw-secret-detail fixture-secret-key-never-leak-9988")
        ),
        query_client=FailingEmbedClient(RuntimeError("429")),
    )
    upload_1 = UploadFile(
        filename="rate_fail.pdf",
        file=BytesIO(pdf_bytes),
        headers=Headers({"content-type": "application/pdf"}),
    )
    doc_1 = asyncio.run(
        upload_and_process_document(
            mongo_db=fake_mongo,
            upload_file=upload_1,
            owner_id="owner-fix-f",
            auto_index=True,
            embedding_service=rate_limit_embedder,
        )
    )
    assert doc_1.processing_status == "processed"
    assert doc_1.embedding_status == "failed"
    assert doc_1.error_message is not None
    assert "rate limit" in doc_1.error_message.lower()
    assert "fixture-secret-key-never-leak-9988" not in doc_1.error_message
    assert "Confidential auto-index document content" not in doc_1.error_message

    # 2) 403 Auth failure during auto-index via HTTP upload + GET /documents/{id} status check
    auth_embedder = EmbeddingService(
        document_client=FailingEmbedClient(
            RuntimeError("403 PERMISSION_DENIED fixture-secret-key-never-leak-9988")
        ),
        query_client=FailingEmbedClient(RuntimeError("403")),
    )
    monkeypatch.setattr(
        "app.services.document_service.EmbeddingService",
        lambda *a, **kw: auth_embedder,
        raising=False,
    )
    monkeypatch.setattr(
        "app.services.indexing_service.EmbeddingService",
        lambda *a, **kw: auth_embedder,
    )

    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: fake_mongo

    try:
        with TestClient(app) as client:
            assert client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Fix F User",
                    "email": "fixf@example.com",
                    "password": "Password123!",
                },
            ).status_code == 201
            lg = client.post(
                "/api/v1/auth/login",
                json={"email": "fixf@example.com", "password": "Password123!"},
            )
            headers = {"Authorization": f"Bearer {lg.json()['access_token']}"}
            client.cookies.clear()

            up_resp = client.post(
                "/api/v1/documents/upload",
                files={"file": ("auth_fail.pdf", pdf_bytes, "application/pdf")},
                headers=headers,
            )
            assert up_resp.status_code == 201
            up_doc = up_resp.json()["document"]
            assert up_doc["embedding_status"] == "failed"
            assert "authentication failed" in (up_doc["error_message"] or "").lower()
            assert "fixture-secret-key-never-leak-9988" not in json.dumps(up_resp.json())

            detail_resp = client.get(f"/api/v1/documents/{up_doc['id']}", headers=headers)
            assert detail_resp.status_code == 200
            assert detail_resp.json()["document"]["embedding_status"] == "failed"
            assert detail_resp.json()["document"]["error_message"] == up_doc["error_message"]
    finally:
        app.dependency_overrides.clear()
        reset_login_rate_limits()
