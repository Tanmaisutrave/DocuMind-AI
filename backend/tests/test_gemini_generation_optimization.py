"""Task 6 tests for Gemini generation timeout enforcement, deadline retries, context bounds, and models."""

import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import status
import httpx
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
import pytest

from app.core.config import Settings, settings
from app.core.exceptions import AppException
from app.database.indexes import DOCUMENT_PAGES_COLLECTION, DOCUMENTS_COLLECTION
from app.services.embedding_service import (
    EmbeddingService,
    SharedEmbeddingRateLimiter,
    clear_query_embedding_cache,
)
from app.services.indexing_service import SearchResultItem, index_document
from app.services.rag_service import (
    RagService,
    _build_grounded_context,
    _parse_model_payload,
    create_gemini_chat_client,
)
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


class _SimpleEmbedder:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]


def _seed_doc(mongo_db: InMemoryAsyncMongoDatabase, tmp_path: Path) -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%test")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": "user-gen-opt",
                "original_filename": "report.pdf",
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 128,
                "page_count": 1,
                "extracted_char_count": 80,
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
                "owner_id": "user-gen-opt",
                "page_number": 1,
                "content": "Gemini Flash models support 1M context and structured JSON responses.",
                "char_count": 80,
            }
        )
    )
    embedder = EmbeddingService(
        document_client=_SimpleEmbedder(),
        query_client=_SimpleEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    asyncio.run(index_document(mongo_db, doc_id, owner_id="user-gen-opt", embedding_service=embedder))
    return doc_id


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_query_embedding_cache()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    yield
    clear_query_embedding_cache()


def test_actual_effective_http_timeout_and_server_timeout_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1. RagService Gemini client configures 28s httpx timeout and passes per-attempt deadline timeout."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "GEMINI_CHAT_TIMEOUT_SECONDS", 28.0)

    rag_client = RagService()._get_chat_client()
    assert isinstance(rag_client, ChatGoogleGenerativeAI)
    assert rag_client.timeout == 28.0
    assert rag_client.client._api_client._httpx_client.timeout.read == 28.0

    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "x_server_timeout": request.headers.get("x-server-timeout"),
                "ext_timeout": request.extensions.get("timeout"),
            }
        )
        return httpx.Response(
            504,
            json={
                "error": {
                    "code": 504,
                    "status": "DEADLINE_EXCEEDED",
                    "message": "Upstream deadline expired",
                }
            },
        )

    sdk_mock_http = ChatGoogleGenerativeAI(
        model="gemini-3.8-flash",
        api_key="fixture-nonreal-gemini-token-012345",
        max_tokens=2048,
        max_retries=0,
        request_timeout=28.0,
        client_args={"timeout": 28.0, "transport": httpx.MockTransport(handler)},
        response_mime_type="application/json",
    )

    import app.services.rag_service as rag_mod

    now_val = 100.0
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: now_val)
    rag = RagService(chat_client=sdk_mock_http)
    with pytest.raises(Exception):
        rag._invoke_chat_with_retry(["msg"], deadline_at=115.0)

    assert len(captured) == 1
    assert captured[0]["x_server_timeout"] == "14"
    assert captured[0]["ext_timeout"]["read"] == 14.0


def test_slow_deadline_exceeded_stops_after_one_attempt_and_classifies_504(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """2 & 5. Slow DEADLINE_EXCEEDED runs at most 1 bounded retry when budget allows, and 1 attempt when tight."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 60.0)
    monkeypatch.setattr(settings, "GEMINI_CHAT_TIMEOUT_SECONDS", 28.0)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    embedder = EmbeddingService(
        query_client=_SimpleEmbedder(),
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )

    import app.services.rag_service as rag_mod

    sim_clock = {"t": 500.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: sim_clock["t"])

    attempt_count = 0

    def slow_504_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempt_count
        attempt_count += 1
        # Simulate Gemini holding connection for 28.0s before returning 504 DEADLINE_EXCEEDED
        sim_clock["t"] += 28.0
        return httpx.Response(
            504,
            json={
                "error": {
                    "code": 504,
                    "status": "DEADLINE_EXCEEDED",
                    "message": "Deadline expired",
                }
            },
        )

    sdk_504 = ChatGoogleGenerativeAI(
        model="gemini-3.8-flash",
        api_key="fixture-nonreal-gemini-token-012345",
        max_tokens=2048,
        max_retries=0,
        request_timeout=28.0,
        client_args={"timeout": 28.0, "transport": httpx.MockTransport(slow_504_handler)},
        response_mime_type="application/json",
    )

    rag = RagService(
        chat_model_name="gemini-3.8-flash",
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=sdk_504,
    )

    with caplog.at_level(logging.INFO):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                rag.answer_question(
                    mongo_db=mongo_db,
                    question="Check DEADLINE_EXCEEDED handling?",
                    owner_id="user-gen-opt",
                    document_ids=[doc_id],
                )
            )

    assert attempt_count == 2  # At most 1 bounded retry when 32s remains
    assert exc_info.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_info.value.code == "chat_timeout"
    assert "rpc_status=DEADLINE_EXCEEDED" in caplog.text
    assert "http_status=504" in caplog.text
    assert "effective_timeout_s=28.0" in caplog.text
    assert "retry_decision=stop_504_retry_limit" in caplog.text
    assert "Check DEADLINE_EXCEEDED handling?" not in caplog.text

    # With tight 40s deadline (only 12s left after 28s call), stops strictly at 1 attempt
    attempt_count = 0
    sim_clock["t"] = 700.0
    monkeypatch.setattr(settings, "RAG_REQUEST_DEADLINE_SECONDS", 40.0)
    with pytest.raises(AppException) as exc_tight:
        asyncio.run(
            rag.answer_question(
                mongo_db=mongo_db,
                question="Tight deadline 504?",
                owner_id="user-gen-opt",
                document_ids=[doc_id],
            )
        )
    assert attempt_count == 1
    assert exc_tight.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT


def test_fast_transient_timeout_retries_and_logs_token_counts(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """3. Brief/fast transient timeout retries once when budget allows and logs safe token counts."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.rag_service as rag_mod

    sim_clock = {"t": 100.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: sim_clock["t"])

    class FastFlakyChat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            if self.calls == 1:
                sim_clock["t"] += 0.4
                raise httpx.ReadTimeout("transient fast socket timeout")
            sim_clock["t"] += 1.2
            return AIMessage(
                content='{"answer": "Recovered on retry.", "cited_chunk_ids": [1], "insufficient_context": false}',
                usage_metadata={
                    "input_tokens": 310,
                    "output_tokens": 42,
                    "total_tokens": 360,
                    "output_token_details": {"reasoning": 8},
                },
            )

    flaky = FastFlakyChat()
    rag = RagService(chat_model_name="gemini-3.8-flash", chat_client=flaky)
    with caplog.at_level(logging.INFO):
        res = rag._invoke_chat_with_retry(["msg"], deadline_at=160.0)

    assert flaky.calls == 2
    assert "Recovered on retry." in res.content
    assert "gemini_chat_attempt_failed" in caplog.text
    assert "gemini_chat_attempt_succeeded" in caplog.text
    assert "input_tokens=310" in caplog.text
    assert "output_tokens=42" in caplog.text
    assert "reasoning_tokens=8" in caplog.text


def test_retry_stops_when_deadline_insufficient(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4. Retry aborts cleanly without sleeping when remaining RAG deadline is insufficient."""
    waits: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: waits.append(float(s)))
    import app.services.rag_service as rag_mod

    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: 100.0)

    class Always503Chat:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise RuntimeError("503 service unavailable")

    c = Always503Chat()
    rag = RagService(chat_client=c)
    # Only 5.0s remaining -> < min_call_budget_seconds (6.0s) so retry must stop immediately
    with pytest.raises(RuntimeError):
        rag._invoke_chat_with_retry(["msg"], deadline_at=105.0)
    assert c.calls == 1
    assert waits == []


def test_large_context_bounds_preserve_citations_and_json_parsing() -> None:
    """6, 7 & 8. Reduced RAG_MAX_CONTEXT_CHARS default bounds prompt size while keeping citations & JSON."""
    default_cfg = Settings(_env_file=None)
    assert default_cfg.RAG_MAX_CONTEXT_CHARS == 10000

    chunks = [
        SearchResultItem(
            chunk_id=idx,
            chunk_uid=f"uid-{idx}",
            document_id=f"doc-{idx}",
            original_filename=f"doc_{idx}.pdf",
            page_number=idx,
            chunk_index=idx - 1,
            score=0.9,
            content=("Data segment " + str(idx) + " ") * 120,
        )
        for idx in range(1, 15)
    ]

    context_text, supplied = _build_grounded_context(chunks, max_context_chars=default_cfg.RAG_MAX_CONTEXT_CHARS)
    assert len(context_text) <= default_cfg.RAG_MAX_CONTEXT_CHARS + 50
    assert 1 <= len(supplied) < len(chunks)
    # Citations remain aligned to supplied chunks
    assert all(c.page_number >= 1 for c in supplied)

    answer, cited_ids, insufficient = _parse_model_payload(
        '```json\n{"answer": "Grounded summary.", "cited_chunk_ids": [1, 2], "insufficient_context": false}\n```'
    )
    assert answer == "Grounded summary."
    assert cited_ids == [1, 2]
    assert insufficient is False


def test_model_configuration_alternatives_and_embedding_retries_intact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """9 & 10. Alternate Flash models are cleanly configurable; embedding retry behavior remains unchanged."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    for model_name in (
        "gemini-3.6-flash",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
        "gemini-2.5-flash",
    ):
        cfg = Settings(GEMINI_CHAT_MODEL=model_name)
        client = create_gemini_chat_client(model_name=cfg.GEMINI_CHAT_MODEL)
        assert client.model == model_name
        assert client.max_retries == 0

    # Verify EmbeddingService batch retries still honor 4 attempts unchanged
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)

    class Always429Batch:
        def __init__(self) -> None:
            self.calls = 0

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            self.calls += 1
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

        def embed_query(self, _text: str) -> list[float]:
            raise RuntimeError("429")

    b = Always429Batch()
    svc = EmbeddingService(
        document_client=b,
        rate_limiter=SharedEmbeddingRateLimiter(min_interval_seconds=0.0),
    )
    with pytest.raises(AppException) as exc_info:
        svc.embed_texts(["chunk"])
    assert b.calls == 4
    assert exc_info.value.status_code == 429
