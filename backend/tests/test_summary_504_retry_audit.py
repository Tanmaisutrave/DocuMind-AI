"""Offline regression tests for summary_map 504 retries, deadline stops, logging, and map checkpoints."""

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
from langchain_google_genai.chat_models import _handle_server_error
import pytest

from app.core.config import settings
from app.core.exceptions import AppException
from app.database.indexes import (
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENT_SUMMARIES_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from app.main import _configure_app_logging
from app.services.summary_service import clear_summary_map_checkpoints, summarize_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_sdk_error(status_code: int, rpc_status: str, wrap_server_error: bool = False) -> Exception:
    req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/test")
    resp = httpx.Response(
        status_code,
        json={"error": {"code": status_code, "message": "Upstream error", "status": rpc_status}},
        request=req,
    )
    try:
        APIError.raise_for_response(resp)
    except APIError as sdk_err:
        if wrap_server_error:
            try:
                _handle_server_error(sdk_err)  # type: ignore[arg-type]
            except Exception as wrapped:
                return wrapped
        return sdk_err
    raise AssertionError("Expected APIError")


def _seed_multibatch_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    tmp_path: Path,
    owner_id: str = "summary-audit-user",
) -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%summary504audit")
    pages = [
        (1, "Page 1 financial performance revenue growth 18% " * 8),
        (2, "Page 2 infrastructure efficiency cost reductions " * 8),
    ]
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "quarterly_report.pdf",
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
    clear_summary_map_checkpoints()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")
    yield
    clear_summary_map_checkpoints()


def test_1_and_3_and_5_summary_map_transient_504_retries_logs_warning_and_persists(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1, 3, 5. Transient 504 on summary_map retries, emits WARNING retry logs with attempts, and persists."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.rag_service as rag_mod

    clock = {"t": 100.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    # Verify _configure_app_logging sets INFO on app logger cleanly
    app_logger = logging.getLogger("app")
    prev_level = app_logger.level
    app_logger.setLevel(logging.NOTSET)
    try:
        _configure_app_logging()
        assert app_logger.level == logging.INFO
    finally:
        app_logger.setLevel(prev_level)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_multibatch_doc(mongo_db, tmp_path, owner_id="user-map-retry")
    transient_504 = _make_sdk_error(504, "DEADLINE_EXCEEDED", wrap_server_error=True)

    calls: list[str] = []
    batch2_failed_once = False

    class TransientMap504Client:
        def invoke(self, msgs) -> AIMessage:
            nonlocal batch2_failed_once
            sys_txt = msgs[0].content
            human_txt = msgs[1].content
            clock["t"] += 2.0  # Fast <10s per attempt so transient 504 is eligible for retry
            if "Summarize this section" in sys_txt:
                if "Section 1 of" in human_txt:
                    calls.append("map_1")
                    return AIMessage(content=json.dumps({"section_summary": "Section 1 revenue rose 18%."}))
                calls.append("map_2")
                if not batch2_failed_once:
                    batch2_failed_once = True
                    raise transient_504
                return AIMessage(content=json.dumps({"section_summary": "Section 2 costs fell."}))
            calls.append("reduce_final")
            return AIMessage(content=json.dumps({"summary": "Final summary: revenue +18%, lower costs."}))

    with caplog.at_level(logging.WARNING):
        res = asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="user-map-retry",
                batch_char_limit=600,
                chat_client=TransientMap504Client(),
            )
        )

    assert calls == ["map_1", "map_2", "map_2", "reduce_final"]
    assert res.cached is False
    assert "Final summary: revenue +18%" in res.summary
    assert len(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].docs) == 1
    assert "gemini_retry_decision" in caplog.text
    assert "stage=summary_map" in caplog.text
    assert "retry_decision=retry" in caplog.text
    assert "attempt=1 next_attempt=2 max_attempts=3" in caplog.text


def test_2_summary_map_stops_when_remaining_deadline_insufficient(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """2 & 3. Summary map stops without sleeping when remaining deadline cannot fit wait + next call."""
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(float(s)))
    import app.services.rag_service as rag_mod

    clock = {"t": 200.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(settings, "SUMMARY_REQUEST_DEADLINE_SECONDS", 20.0)

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_multibatch_doc(mongo_db, tmp_path, owner_id="user-map-budget")
    err_504 = _make_sdk_error(504, "DEADLINE_EXCEEDED", wrap_server_error=True)

    calls = 0

    class TightBudget504Client:
        def invoke(self, _msgs):
            nonlocal calls
            calls += 1
            clock["t"] += 13.0  # Leaves only 7.0s < remaining threshold/wait budget
            raise err_504

    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                summarize_document(
                    mongo_db=mongo_db,
                    document_id=doc_id,
                    summary_type="brief",
                    owner_id="user-map-budget",
                    batch_char_limit=600,
                    chat_client=TightBudget504Client(),
                )
            )

    assert calls == 1
    assert sleeps == []
    assert exc_info.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert "gemini_retry_decision" in caplog.text
    assert "attempt=1 max_attempts=3" in caplog.text
    assert "retry_decision=stop_" in caplog.text
    assert "final_outcome=failed" in caplog.text


def test_4_and_5_partial_map_checkpoints_reused_after_504_failure_and_succeed_on_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4 & 5. Partial map results survive 504 failure on a later batch and finish + persist on retry."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.rag_service as rag_mod

    clock = {"t": 300.0}
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_multibatch_doc(mongo_db, tmp_path, owner_id="user-map-ckpt")
    slow_504 = _make_sdk_error(504, "DEADLINE_EXCEEDED", wrap_server_error=True)

    observed: list[str] = []
    fail_batch_2 = True

    class Partial504Client:
        def invoke(self, msgs) -> AIMessage:
            sys_txt = msgs[0].content
            human_txt = msgs[1].content
            if "Summarize this section" in sys_txt:
                if "Section 1 of" in human_txt:
                    observed.append("map_1")
                    clock["t"] += 2.0
                    return AIMessage(content=json.dumps({"section_summary": "Section 1 checkpointed."}))
                observed.append("map_2")
                if fail_batch_2:
                    clock["t"] += 28.0  # Slow 504 -> stops batch 2
                    raise slow_504
                clock["t"] += 1.0
                return AIMessage(content=json.dumps({"section_summary": "Section 2 recovered."}))
            observed.append("reduce_final")
            return AIMessage(content=json.dumps({"summary": "Final summary combining checkpoint 1 and 2."}))

    client = Partial504Client()
    with pytest.raises(AppException) as exc_fail:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="detailed",
                owner_id="user-map-ckpt",
                batch_char_limit=600,
                chat_client=client,
            )
        )
    assert exc_fail.value.status_code == 504
    assert observed == ["map_1", "map_2"]
    assert len(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].docs) == 0

    # Subsequent request reuses Batch 1 checkpoint without repeating map_1 call and persists final summary
    fail_batch_2 = False
    observed.clear()
    res = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="detailed",
            owner_id="user-map-ckpt",
            batch_char_limit=600,
            chat_client=client,
        )
    )
    assert observed == ["map_2", "reduce_final"]
    assert res.cached is False
    assert "Final summary combining checkpoint 1 and 2." in res.summary
    assert len(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].docs) == 1

    # Next call serves persisted MongoDB cache with zero Gemini calls
    observed.clear()
    res_cached = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="detailed",
            owner_id="user-map-ckpt",
            batch_char_limit=600,
            chat_client=client,
        )
    )
    assert observed == []
    assert res_cached.cached is True


def test_6_summary_map_never_retries_permanent_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """6. Permanent auth and invalid-request errors run strictly 1 attempt on summary_map."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_multibatch_doc(mongo_db, tmp_path, owner_id="user-map-perm")

    for code, rpc_status, expected_app_code in (
        (401, "UNAUTHENTICATED", "chat_auth_failed"),
        (403, "PERMISSION_DENIED", "chat_auth_failed"),
        (400, "INVALID_ARGUMENT", "chat_invalid_request"),
        (404, "NOT_FOUND", "chat_invalid_request"),
    ):
        perm_err = _make_sdk_error(code, rpc_status)
        calls = 0

        class PermClient:
            def invoke(self, _msgs):
                nonlocal calls
                calls += 1
                raise perm_err

        caplog.clear()
        with caplog.at_level(logging.WARNING):
            with pytest.raises(AppException) as exc_info:
                asyncio.run(
                    summarize_document(
                        mongo_db=mongo_db,
                        document_id=doc_id,
                        summary_type="brief",
                        owner_id="user-map-perm",
                        batch_char_limit=600,
                        chat_client=PermClient(),
                    )
                )
        assert calls == 1
        assert exc_info.value.code == expected_app_code
        assert "retry_decision=stop_permanent" in caplog.text
        assert "attempt=1 max_attempts=3" in caplog.text
