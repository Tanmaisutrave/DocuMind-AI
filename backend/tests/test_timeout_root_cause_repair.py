"""Offline regression tests verifying Gemini ~28s timeout root-cause fixes."""

import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import status
import httpx
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai._common import GoogleGenerativeAIError
from pydantic import ValidationError
import pytest

from app.core.config import Settings, settings
from app.core.exceptions import AppException
from app.database.indexes import (
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENT_SUMMARIES_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from app.services.embedding_service import (
    EmbeddingService,
    SharedEmbeddingRateLimiter,
    _is_transient_api_error,
    clear_query_embedding_cache,
)
from app.services.indexing_service import index_document
from app.services.intelligence_utils import get_or_create_chat_client
from app.services.rag_service import (
    RagService,
    _classify_chat_error,
    _map_chat_error_and_diag,
    create_gemini_chat_client,
    supports_thinking_level,
)
from app.services.summary_service import (
    clear_summary_map_checkpoints,
    summarize_document,
)
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


class _FixedEmbedder:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]


def _seed_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    tmp_path: Path,
    pages: list[tuple[int, str]],
    owner_id: str = "root-cause-user",
) -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%rootcause")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "handbook.pdf",
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 512,
                "page_count": len(pages),
                "extracted_char_count": sum(len(t) for _, t in pages),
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
                    "page_number": pnum,
                    "content": text,
                    "char_count": len(text),
                }
                for pnum, text in pages
            ]
        )
    )
    return doc_id


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_query_embedding_cache()
    clear_summary_map_checkpoints()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "SUMMARY_CHAT_MODEL", None)
    yield
    clear_query_embedding_cache()
    clear_summary_map_checkpoints()


def test_default_timeouts_deadlines_and_thinking_level_separation() -> None:
    """Chat and Summary have distinct deadlines (> 28s per call) and bounded thinking_level."""
    cfg = Settings(_env_file=None)
    assert cfg.GEMINI_CHAT_MODEL == "gemini-3.8-flash"
    assert cfg.GEMINI_EMBEDDING_MODEL == "gemini-embedding-001"
    assert cfg.SUMMARY_CHAT_MODEL is None
    assert cfg.GEMINI_THINKING_LEVEL == "low"
    assert cfg.SUMMARY_THINKING_LEVEL == "low"
    assert cfg.GEMINI_CHAT_TIMEOUT_SECONDS == 40.0
    assert cfg.RAG_REQUEST_DEADLINE_SECONDS == 70.0
    assert cfg.SUMMARY_PER_CALL_TIMEOUT_SECONDS == 45.0
    assert cfg.SUMMARY_REQUEST_DEADLINE_SECONDS == 150.0
    assert cfg.SUMMARY_MAX_RETRY_ATTEMPTS == 3

    with pytest.raises(ValidationError):
        Settings(_env_file=None, GEMINI_THINKING_LEVEL="extreme")


def test_gemini_client_applies_low_thinking_level_and_40s_45s_timeouts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RagService and summary clients apply thinking_level='low' without sending X-Server-Timeout: 28."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "GEMINI_THINKING_LEVEL", "low")
    monkeypatch.setattr(settings, "GEMINI_CHAT_TIMEOUT_SECONDS", 40.0)
    monkeypatch.setattr(settings, "SUMMARY_PER_CALL_TIMEOUT_SECONDS", 45.0)

    assert supports_thinking_level("gemini-3.8-flash") is True

    rag_client = RagService()._get_chat_client()
    assert isinstance(rag_client, ChatGoogleGenerativeAI)
    assert rag_client.model == "gemini-3.8-flash"
    assert rag_client.timeout == 40.0
    assert rag_client.max_retries == 0
    assert rag_client.reasoning_effort == "low"

    intel_client, active_model = get_or_create_chat_client(
        request_timeout=settings.SUMMARY_PER_CALL_TIMEOUT_SECONDS,
        thinking_level=settings.SUMMARY_THINKING_LEVEL,
    )
    assert active_model == "gemini-3.8-flash"
    assert isinstance(intel_client, ChatGoogleGenerativeAI)
    assert intel_client.timeout == 45.0
    assert intel_client.max_retries == 0
    assert intel_client.reasoning_effort == "low"

    # Separate summary model override works cleanly without changing chat model
    monkeypatch.setattr(settings, "SUMMARY_CHAT_MODEL", "gemini-3.5-flash-lite")
    override_client, override_model = get_or_create_chat_client(
        model_name=settings.SUMMARY_CHAT_MODEL,
        request_timeout=settings.SUMMARY_PER_CALL_TIMEOUT_SECONDS,
        thinking_level=settings.SUMMARY_THINKING_LEVEL,
    )
    assert override_model == "gemini-3.5-flash-lite"
    assert override_client.model == "gemini-3.5-flash-lite"
    assert RagService().chat_model_name == "gemini-3.8-flash"

    # Explicit override works with zero warnings
    custom = create_gemini_chat_client(thinking_level="minimal")
    assert custom.reasoning_effort == "minimal"
    assert custom._prepare_params(None).thinking_config is not None


def test_error_classification_distinguishes_network_socket_and_deadline_exceeded(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Network connection errors, socket timeouts, and upstream 504 DEADLINE_EXCEEDED classify distinctly."""
    req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/test")
    resp_504 = httpx.Response(
        504,
        json={"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "Deadline expired"}},
        request=req,
    )
    from google.genai.errors import APIError

    try:
        APIError.raise_for_response(resp_504)
    except APIError as api_err:
        deadline_wrapped = GoogleGenerativeAIError("Provider timeout AIzaSySecretShouldNotAppear")
        deadline_wrapped.__cause__ = api_err

    # 1) Upstream 504 DEADLINE_EXCEEDED
    exc_504, diag_504 = _map_chat_error_and_diag(deadline_wrapped)
    assert exc_504.status_code == 504
    assert exc_504.code == "chat_timeout"
    assert diag_504["error_category"] == "upstream_deadline_exceeded"
    assert _is_transient_api_error(deadline_wrapped) is True

    # 2) Client socket ReadTimeout
    sock_err = httpx.ReadTimeout("read timed out")
    exc_sock, diag_sock = _map_chat_error_and_diag(sock_err)
    assert exc_sock.status_code == 504
    assert exc_sock.code == "chat_timeout"
    assert diag_sock["error_category"] == "client_socket_timeout"
    assert _is_transient_api_error(sock_err) is True

    # 3) Wrapped network ConnectError -> transient retryable + chat_network_error (503)
    net_wrapped = GoogleGenerativeAIError("transport layer failed")
    net_wrapped.__cause__ = httpx.ConnectError("Connection refused")
    assert _is_transient_api_error(net_wrapped) is True
    with caplog.at_level(logging.WARNING):
        exc_net = _classify_chat_error(
            net_wrapped,
            context={"model": "gemini-3.8-flash", "operation": "chat_completion"},
        )
    assert exc_net.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_net.code == "chat_network_error"
    assert "error_category=network_connection" in caplog.text
    assert "AIzaSySecretShouldNotAppear" not in caplog.text


def test_summary_partial_map_checkpoint_preserves_progress_and_resets_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mid-map failure preserves completed sections in memory (no DB write) so retry finishes without repeating batch 1."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    mongo_db = InMemoryAsyncMongoDatabase()
    pages = [
        (1, "Section one financial performance revenue growth 18% " * 8),
        (2, "Section two operational efficiency infrastructure cost reductions " * 8),
    ]
    doc_id = _seed_doc(mongo_db, tmp_path, pages=pages, owner_id="resume-user")

    map_calls_per_run: list[str] = []
    fail_second_batch = True

    class PartialFailClient:
        def invoke(self, messages) -> AIMessage:
            sys_txt = messages[0].content
            human_txt = messages[1].content
            if "Summarize this section" in sys_txt:
                if "Section 1 of" in human_txt:
                    map_calls_per_run.append("section_1")
                    return AIMessage(content=json.dumps({"section_summary": "Section 1 financial summary."}))
                map_calls_per_run.append("section_2")
                if fail_second_batch:
                    raise RuntimeError("403 PERMISSION_DENIED simulated stop on batch 2")
                return AIMessage(content=json.dumps({"section_summary": "Section 2 ops summary."}))
            map_calls_per_run.append("reduce_final")
            return AIMessage(content=json.dumps({"summary": "Combined executive summary from sections 1 and 2."}))

    client = PartialFailClient()

    # First run fails on section 2; DB remains clean (zero persisted incomplete summaries)
    with pytest.raises(AppException):
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="resume-user",
                batch_char_limit=600,
                chat_client=client,
            )
        )
    assert map_calls_per_run == ["section_1", "section_2"]
    assert len(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].docs) == 0

    # Immediate retry recovers: reuses cached section_1 without calling Gemini again for section 1
    fail_second_batch = False
    map_calls_per_run.clear()
    res = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            owner_id="resume-user",
            batch_char_limit=600,
            chat_client=client,
        )
    )
    assert map_calls_per_run == ["section_2", "reduce_final"]
    assert "Combined executive summary" in res.summary
    assert len(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].docs) == 1

    # Regenerate clears checkpoints and runs all sections fresh
    map_calls_per_run.clear()
    res_regen = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            regenerate=True,
            owner_id="resume-user",
            batch_char_limit=600,
            chat_client=client,
        )
    )
    assert map_calls_per_run == ["section_1", "section_2", "reduce_final"]
    assert res_regen.cached is False


def test_summary_uses_separate_summary_chat_model_when_configured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """summarize_document uses SUMMARY_CHAT_MODEL when set while leaving GEMINI_CHAT_MODEL for chat."""
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "SUMMARY_CHAT_MODEL", "gemini-3.5-flash-lite")

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path, pages=[(1, "Concise single-page content.")], owner_id="sep-model-user")

    class _SimpleSummaryClient:
        def invoke(self, _msgs) -> AIMessage:
            return AIMessage(content=json.dumps({"summary": "Separate model summary."}))

    res = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            owner_id="sep-model-user",
            chat_client=_SimpleSummaryClient(),
        )
    )
    assert res.model == "gemini-3.5-flash-lite"
    assert RagService().chat_model_name == "gemini-3.8-flash"
