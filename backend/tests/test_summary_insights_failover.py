"""Deterministic offline regression tests for Summary, Insights, and Suggested Questions failover."""

import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from uuid import uuid4

from fastapi import status
from google.genai.errors import APIError
import httpx
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import _handle_client_error, _handle_server_error
import pytest

from app.core.config import Settings, settings
from app.core.exceptions import AppException
from app.database.indexes import (
    DOCUMENT_INSIGHTS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENT_SUMMARIES_COLLECTION,
    DOCUMENTS_COLLECTION,
    SUGGESTED_QUESTIONS_COLLECTION,
)
from app.services.insights_service import extract_document_insights
from app.services.suggested_questions_service import generate_suggested_questions
from app.services.summary_service import clear_summary_map_checkpoints, summarize_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _make_sdk_error(
    status_code: int,
    rpc_status: str,
    headers: dict[str, str] | None = None,
    details: list[dict] | None = None,
) -> Exception:
    req = httpx.Request(
        "POST",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
    )
    payload: dict = {"error": {"code": status_code, "message": "upstream", "status": rpc_status}}
    if details:
        payload["error"]["details"] = details
    resp = httpx.Response(status_code, headers=headers or {}, json=payload, request=req)
    try:
        APIError.raise_for_response(resp)
    except APIError as sdk_err:
        try:
            if 400 <= status_code < 500:
                _handle_client_error(sdk_err, {})  # type: ignore[arg-type]
            else:
                _handle_server_error(sdk_err)  # type: ignore[arg-type]
        except Exception as wrapped:
            return wrapped
    raise AssertionError("Expected APIError")


def _seed_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    tmp_path: Path,
    owner_id: str = "u-sum-fo",
    pages: list[tuple[int, str]] | None = None,
) -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%sumfailover")
    doc_pages = pages or [(1, "DocuSense revenue reached $4.2M with 99.9% reliability.")]
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": "intel_report.pdf",
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 512,
                "page_count": len(doc_pages),
                "extracted_char_count": sum(len(t) for _, t in doc_pages),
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
                    "content": txt,
                    "char_count": len(txt),
                }
                for pnum, txt in doc_pages
            ]
        )
    )
    return doc_id


@pytest.fixture(autouse=True)
def _isolated_summary_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_summary_map_checkpoints()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "SUMMARY_CHAT_MODEL", None)
    monkeypatch.setattr(settings, "SUMMARY_FALLBACK_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "SUMMARY_REQUEST_DEADLINE_SECONDS", 90.0)
    monkeypatch.setattr(settings, "SUMMARY_PER_CALL_TIMEOUT_SECONDS", 28.0)
    monkeypatch.setattr(settings, "SUMMARY_MAX_RETRY_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    yield
    clear_summary_map_checkpoints()


def test_config_and_primary_summary_succeeds_without_fallback(tmp_path: Path) -> None:
    """Primary summary model succeeds on first attempt and never calls SUMMARY_FALLBACK_MODEL."""
    defaults = Settings(_env_file=None)
    assert defaults.SUMMARY_FALLBACK_MODEL == "gemini-3.5-flash-lite"
    assert Settings(_env_file=None, SUMMARY_FALLBACK_MODEL="   ").SUMMARY_FALLBACK_MODEL is None

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)

    class PrimaryOk:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            return AIMessage(content=json.dumps({"summary": "Primary brief summary succeeded."}))

    class FallbackUnused:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise AssertionError("Fallback should not run when primary succeeds")

    p = PrimaryOk()
    f = FallbackUnused()
    res = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            owner_id="u-sum-fo",
            chat_client=p,
            fallback_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=f,
        )
    )
    assert p.calls == 1
    assert f.calls == 0
    assert res.model == "gemini-3.8-flash"
    assert "Primary brief summary" in res.summary


def test_primary_503_activates_summary_fallback_preserving_json_config_and_formats(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Primary 503 activates SUMMARY_FALLBACK_MODEL via ChatGoogleGenerativeAI preserving responseMimeType & Brief/Detailed/Executive."""
    import app.services.intelligence_utils as intel_mod
    import app.services.rag_service as rag_mod
    import app.services.summary_service as sum_mod

    clock = {"t": 100.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(intel_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(sum_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)

    primary_reqs: list[dict] = []
    fallback_reqs: list[dict] = []

    def prim_503_handler(req: httpx.Request) -> httpx.Response:
        primary_reqs.append(json.loads(req.content.decode("utf-8")))
        clock["t"] += 3.0
        return httpx.Response(
            503,
            headers={"x-goog-request-id": "sum-prim-503"},
            json={"error": {"code": 503, "status": "UNAVAILABLE", "message": "Overloaded"}},
            request=req,
        )

    def fb_ok_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        fallback_reqs.append(body)
        clock["t"] += 2.0
        payload = json.dumps({"summary": f"Fallback generated structured summary #{len(fallback_reqs)}."})
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": payload}], "role": "model"}, "finishReason": "STOP"}]},
            request=req,
        )

    p_sdk = ChatGoogleGenerativeAI(
        model="gemini-3.8-flash",
        api_key="fixture-nonreal-gemini-token-012345",
        max_retries=0,
        request_timeout=28.0,
        client_args={"timeout": 28.0, "transport": httpx.MockTransport(prim_503_handler)},
        response_mime_type="application/json",
    )
    f_sdk = ChatGoogleGenerativeAI(
        model="gemini-3.5-flash-lite",
        api_key="fixture-nonreal-gemini-token-012345",
        max_retries=0,
        request_timeout=28.0,
        client_args={"timeout": 28.0, "transport": httpx.MockTransport(fb_ok_handler)},
        response_mime_type="application/json",
    )

    with caplog.at_level(logging.INFO):
        for stype in ("brief", "detailed", "executive"):
            res = asyncio.run(
                summarize_document(
                    mongo_db=mongo_db,
                    document_id=doc_id,
                    summary_type=stype,
                    owner_id="u-sum-fo",
                    chat_client=p_sdk,
                    fallback_model_name="gemini-3.5-flash-lite",
                    fallback_chat_client=f_sdk,
                )
            )
            assert res.model == "gemini-3.5-flash-lite"
            assert res.summary_type == stype
            assert "Fallback generated structured summary" in res.summary

    assert len(primary_reqs) == 3
    assert len(fallback_reqs) == 3
    # Verify JSON structured output setting & prompt context preserved identically on fallback
    for idx in range(3):
        assert fallback_reqs[idx]["generationConfig"]["responseMimeType"] == "application/json"
        assert fallback_reqs[idx]["contents"] == primary_reqs[idx]["contents"]
    assert "intelligence_fallback_activated" in caplog.text
    assert "primary_model=gemini-3.8-flash" in caplog.text
    assert "fallback_model=gemini-3.5-flash-lite" in caplog.text


def test_primary_504_respects_deadline_budget_and_skips_when_tight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Primary 504 fails over when >=15s+reserve remains, and skips fallback when deadline is insufficient."""
    import app.services.intelligence_utils as intel_mod
    import app.services.rag_service as rag_mod
    import app.services.summary_service as sum_mod

    clock = {"t": 200.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(intel_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(sum_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)
    err_504 = _make_sdk_error(504, "DEADLINE_EXCEEDED")

    class Slow504Primary:
        def __init__(self, cost_s: float) -> None:
            self.calls = 0
            self.cost_s = cost_s

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += self.cost_s
            raise err_504

    class FallbackOk:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += 2.0
            return AIMessage(content=json.dumps({"summary": "Fallback succeeded after 504."}))

    # 1) Ample budget (90s deadline, primary took 27s -> 63s remaining) -> fails over and succeeds
    p1 = Slow504Primary(cost_s=27.0)
    f1 = FallbackOk()
    res1 = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            owner_id="u-sum-fo",
            chat_client=p1,
            fallback_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=f1,
        )
    )
    assert p1.calls == 1
    assert f1.calls == 1
    assert res1.model == "gemini-3.5-flash-lite"

    # 2) Tight budget (35s deadline, primary took 25s -> 10s left < 15s + 1s reserve) -> skips fallback
    clock["t"] = 300.0
    monkeypatch.setattr(settings, "SUMMARY_REQUEST_DEADLINE_SECONDS", 35.0)
    p2 = Slow504Primary(cost_s=25.0)
    f2 = FallbackOk()
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_tight:
            asyncio.run(
                summarize_document(
                    mongo_db=mongo_db,
                    document_id=doc_id,
                    summary_type="detailed",
                    owner_id="u-sum-fo",
                    chat_client=p2,
                    fallback_model_name="gemini-3.5-flash-lite",
                    fallback_chat_client=f2,
                )
            )
    assert p2.calls == 1
    assert f2.calls == 0
    assert exc_tight.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_tight.value.code == "chat_timeout"
    assert "intelligence_fallback_skipped" in caplog.text


def test_retry_after_honored_in_full_and_skipped_when_budget_exceeded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Retry-After=2s & 18s (>12s) are respected in full; oversized Retry-After skips fallback cleanly."""
    import app.services.intelligence_utils as intel_mod
    import app.services.rag_service as rag_mod
    import app.services.summary_service as sum_mod

    clock = {"t": 400.0}
    sleeps: list[float] = []

    def sim_sleep(secs: float) -> None:
        sleeps.append(float(secs))
        clock["t"] += float(secs)

    monkeypatch.setattr("tenacity.nap.time.sleep", sim_sleep)
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(intel_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(sum_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)

    class Prim503Header:
        def __init__(self, delay_hdr: str, cost_s: float = 2.0) -> None:
            self.calls = 0
            self.cost_s = cost_s
            self.err = _make_sdk_error(503, "UNAVAILABLE", headers={"Retry-After": delay_hdr})

        def invoke(self, _msgs):
            self.calls += 1
            clock["t"] += self.cost_s
            raise self.err

    class FallbackWaitAssert:
        def __init__(self, min_t: float) -> None:
            self.calls = 0
            self.min_t = min_t

        def invoke(self, _msgs):
            self.calls += 1
            assert clock["t"] >= self.min_t - 1e-9
            return AIMessage(content=json.dumps({"summary": "Recovered after Retry-After."}))

    # 1) Retry-After=2s
    sleeps.clear()
    clock["t"] = 400.0
    fb2 = FallbackWaitAssert(min_t=404.0)
    r2 = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            owner_id="u-sum-fo",
            chat_client=Prim503Header("2"),
            fallback_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=fb2,
        )
    )
    assert sleeps == [2.0]
    assert fb2.calls == 1
    assert r2.model == "gemini-3.5-flash-lite"

    # 2) Retry-After=18s (>12s local cap) is NOT shortened
    sleeps.clear()
    clock["t"] = 500.0
    fb18 = FallbackWaitAssert(min_t=520.0)
    r18 = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="detailed",
            owner_id="u-sum-fo",
            chat_client=Prim503Header("18"),
            fallback_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=fb18,
        )
    )
    assert sleeps == [18.0]
    assert fb18.calls == 1
    assert r18.model == "gemini-3.5-flash-lite"

    # 3) Retry-After=75s exceeds remaining 90s budget (90 - 12 - 75 - 1 = 2s < 6s) -> skips fallback
    sleeps.clear()
    clock["t"] = 600.0
    fb_skip = FallbackWaitAssert(min_t=9999.0)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AppException) as exc_skip:
            asyncio.run(
                summarize_document(
                    mongo_db=mongo_db,
                    document_id=doc_id,
                    summary_type="executive",
                    owner_id="u-sum-fo",
                    chat_client=Prim503Header("75", cost_s=12.0),
                    fallback_model_name="gemini-3.5-flash-lite",
                    fallback_chat_client=fb_skip,
                )
            )
    assert sleeps == []
    assert fb_skip.calls == 0
    assert exc_skip.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_skip.value.code == "chat_upstream_unavailable"
    assert "intelligence_fallback_skipped" in caplog.text


def test_permanent_errors_never_trigger_fallback_and_fallback_failures_classify_clearly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auth, invalid-request, and RPD errors skip fallback; invalid or 503 fallback fails cleanly."""
    import app.services.intelligence_utils as intel_mod
    import app.services.rag_service as rag_mod
    import app.services.summary_service as sum_mod

    clock = {"t": 700.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(intel_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(sum_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(mongo_db, tmp_path)

    class FixedErrClient:
        def __init__(self, err: Exception) -> None:
            self.calls = 0
            self.err = err

        def invoke(self, _msgs):
            self.calls += 1
            raise self.err

    # 1) Primary 403, 400, and 429 RPD must NEVER call fallback
    rpd_err = _make_sdk_error(
        429,
        "RESOURCE_EXHAUSTED",
        details=[
            {
                "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}],
            }
        ],
    )
    for err, expected_code in (
        (_make_sdk_error(403, "PERMISSION_DENIED"), "chat_auth_failed"),
        (_make_sdk_error(400, "INVALID_ARGUMENT"), "chat_invalid_request"),
        (rpd_err, "chat_daily_quota_exceeded"),
    ):
        p = FixedErrClient(err)
        f = FixedErrClient(_make_sdk_error(503, "UNAVAILABLE"))
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                summarize_document(
                    mongo_db=mongo_db,
                    document_id=doc_id,
                    summary_type="brief",
                    owner_id="u-sum-fo",
                    chat_client=p,
                    fallback_model_name="gemini-3.5-flash-lite",
                    fallback_chat_client=f,
                )
            )
        assert p.calls == 1
        assert f.calls == 0
        assert exc_info.value.code == expected_code

    # 2) Invalid fallback model (404) -> clear 502 chat_invalid_request, no retry loop
    p_503 = FixedErrClient(_make_sdk_error(503, "UNAVAILABLE"))
    f_404 = FixedErrClient(_make_sdk_error(404, "NOT_FOUND"))
    with pytest.raises(AppException) as exc_fb_404:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="u-sum-fo",
                chat_client=p_503,
                fallback_model_name="gemini-bad-fallback-404",
                fallback_chat_client=f_404,
            )
        )
    assert p_503.calls == 1
    assert f_404.calls == 1
    assert exc_fb_404.value.status_code == status.HTTP_502_BAD_GATEWAY
    assert exc_fb_404.value.code == "chat_invalid_request"
    assert "gemini-bad-fallback-404" in exc_fb_404.value.message

    # 3) Double 503 -> bounded failure with clear provider-unavailability error
    p_503_2 = FixedErrClient(_make_sdk_error(503, "UNAVAILABLE"))
    f_503_2 = FixedErrClient(_make_sdk_error(503, "UNAVAILABLE"))
    with pytest.raises(AppException) as exc_both_503:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="detailed",
                owner_id="u-sum-fo",
                chat_client=p_503_2,
                fallback_model_name="gemini-3.5-flash-lite",
                fallback_chat_client=f_503_2,
            )
        )
    assert p_503_2.calls == 1
    assert 1 <= f_503_2.calls <= 2
    assert exc_both_503.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_both_503.value.code == "chat_upstream_unavailable"
    assert "providers are temporarily unavailable" in exc_both_503.value.message.lower()


def test_map_reduce_failover_preserves_checkpoints_without_recomputing_completed_sections(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mid-map failover saves checkpoints; subsequent retry reuses completed batches without re-running them."""
    import app.services.intelligence_utils as intel_mod
    import app.services.rag_service as rag_mod
    import app.services.summary_service as sum_mod

    clock = {"t": 800.0}
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(rag_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(intel_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(sum_mod.time, "monotonic", lambda: clock["t"])

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(
        mongo_db,
        tmp_path,
        pages=[
            (1, "Section alpha revenue details. " * 13),
            (2, "Section beta operational highlights. " * 13),
            (3, "Section gamma architecture summary. " * 13),
        ],
    )
    err_503 = _make_sdk_error(503, "UNAVAILABLE")
    err_504 = _make_sdk_error(504, "DEADLINE_EXCEEDED")

    recorded: list[str] = []
    fail_section_3_once = True

    class MapPrimary:
        def invoke(self, msgs):
            human_txt = msgs[1].content
            if "Section 1 of 3" in human_txt:
                recorded.append("prim:map1")
                return AIMessage(content=json.dumps({"section_summary": "Alpha checkpoint."}))
            if "Section 2 of 3" in human_txt:
                recorded.append("prim:map2_503")
                raise err_503
            recorded.append("prim:other")
            return AIMessage(content=json.dumps({"section_summary": "Unexpected primary."}))

    class MapFallback:
        def invoke(self, msgs):
            nonlocal fail_section_3_once
            sys_txt = msgs[0].content
            human_txt = msgs[1].content
            if "Summarize this section" in sys_txt:
                if "Section 2 of 3" in human_txt:
                    recorded.append("fb:map2_ok")
                    return AIMessage(content=json.dumps({"section_summary": "Beta fallback checkpoint."}))
                if "Section 3 of 3" in human_txt:
                    if fail_section_3_once:
                        fail_section_3_once = False
                        recorded.append("fb:map3_504")
                        clock["t"] += 20.0
                        raise err_504
                    recorded.append("fb:map3_ok")
                    return AIMessage(content=json.dumps({"section_summary": "Gamma checkpoint."}))
            recorded.append("fb:reduce_ok")
            return AIMessage(content=json.dumps({"summary": "Final map-reduce summary across alpha beta gamma."}))

    # Run 1: Map1 succeeds on primary, Map2 fails over to fallback & saves checkpoint, Map3 hits slow 504
    with pytest.raises(AppException) as exc_mid:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="executive",
                owner_id="u-sum-fo",
                batch_char_limit=500,
                chat_client=MapPrimary(),
                fallback_model_name="gemini-3.5-flash-lite",
                fallback_chat_client=MapFallback(),
            )
        )
    assert exc_mid.value.code == "chat_timeout"
    assert recorded == ["prim:map1", "prim:map2_503", "fb:map2_ok", "fb:map3_504"]

    # Run 2: Reuses Map1 & Map2 checkpoints cleanly -> executes only Map3 + Reduce!
    recorded.clear()

    class RetryPrimary:
        def invoke(self, msgs):
            recorded.append("retry_prim")
            if "Section 3 of 3" in msgs[1].content:
                return AIMessage(content=json.dumps({"section_summary": "Gamma checkpoint."}))
            return AIMessage(content=json.dumps({"summary": "Final map-reduce summary via primary."}))

    res = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="executive",
            owner_id="u-sum-fo",
            batch_char_limit=500,
            chat_client=RetryPrimary(),
            fallback_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=MapFallback(),
        )
    )
    assert recorded == ["retry_prim", "retry_prim"]
    assert res.model == "gemini-3.8-flash"
    assert "Final map-reduce summary" in res.summary


def test_concurrent_summary_requests_stay_isolated(
    tmp_path: Path,
) -> None:
    """Two concurrent summary requests isolate primary vs fallback models with zero cross-pollution."""
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_a = _seed_doc(mongo_db, tmp_path, owner_id="u-conc-a", pages=[(1, "Doc Alpha financial data.")])
    doc_b = _seed_doc(mongo_db, tmp_path, owner_id="u-conc-b", pages=[(1, "Doc Beta operational data.")])
    err_503 = _make_sdk_error(503, "UNAVAILABLE")
    barrier = threading.Barrier(2, timeout=3.0)

    class ConcPrimary:
        def invoke(self, msgs):
            barrier.wait()
            if "Doc Alpha" in msgs[1].content:
                raise err_503
            return AIMessage(content=json.dumps({"summary": "Primary Beta summary."}))

    class ConcFallback:
        def invoke(self, _msgs):
            return AIMessage(content=json.dumps({"summary": "Fallback Alpha summary."}))

    async def _run_both():
        return await asyncio.gather(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_a,
                summary_type="brief",
                owner_id="u-conc-a",
                chat_client=ConcPrimary(),
                fallback_model_name="gemini-3.5-flash-lite",
                fallback_chat_client=ConcFallback(),
            ),
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_b,
                summary_type="brief",
                owner_id="u-conc-b",
                chat_client=ConcPrimary(),
                fallback_model_name="gemini-3.5-flash-lite",
                fallback_chat_client=ConcFallback(),
            ),
        )

    res_a, res_b = asyncio.run(_run_both())
    assert res_a.model == "gemini-3.5-flash-lite"
    assert "Fallback Alpha" in res_a.summary
    assert res_b.model == "gemini-3.8-flash"
    assert "Primary Beta" in res_b.summary


def test_insights_and_suggested_questions_failover_and_preserve_citations_and_persistence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Insights and suggested questions fail over on primary 503, preserve citations/categories, and record fallback model."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_doc(
        mongo_db,
        tmp_path,
        pages=[(1, "DocuSense processed 1200 documents with 99.9% uptime in 2026.")],
    )
    err_503 = _make_sdk_error(503, "UNAVAILABLE")

    class PrimaryFails503:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            raise err_503

    class InsightsFallback:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            return AIMessage(
                content=json.dumps(
                    {
                        "main_topics": ["Document Throughput"],
                        "keywords": ["uptime", "throughput"],
                        "findings": [
                            {
                                "title": "High Availability",
                                "description": "99.9% uptime achieved in 2026.",
                                "category": "Results",
                                "page_numbers": [1, 99],  # 99 must be sanitized out
                            }
                        ],
                        "key_facts": ["Processed 1200 documents."],
                        "conclusions": ["Platform meets SLA targets."],
                        "named_entities": ["DocuSense"],
                        "dates_and_numbers": ["2026", "99.9%"],
                    }
                )
            )

    pi = PrimaryFails503()
    fi = InsightsFallback()
    ins_res = asyncio.run(
        extract_document_insights(
            mongo_db=mongo_db,
            document_id=doc_id,
            owner_id="u-sum-fo",
            chat_client=pi,
            fallback_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=fi,
        )
    )
    assert pi.calls == 1
    assert fi.calls == 1
    assert ins_res.model == "gemini-3.5-flash-lite"
    assert ins_res.findings[0].page_numbers == [1]
    stored_ins = asyncio.run(mongo_db[DOCUMENT_INSIGHTS_COLLECTION].find_one({"document_id": doc_id}))
    assert stored_ins is not None
    assert stored_ins["model_name"] == "gemini-3.5-flash-lite"

    class QuestionsFallback:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _msgs):
            self.calls += 1
            return AIMessage(
                content=json.dumps(
                    {
                        "questions": [
                            {"question": "What uptime did DocuSense achieve in 2026", "category": "Evidence & Numbers"},
                            {"question": "How many documents were processed?", "category": "Important Facts"},
                        ]
                    }
                )
            )

    pq = PrimaryFails503()
    fq = QuestionsFallback()
    q_res = asyncio.run(
        generate_suggested_questions(
            mongo_db=mongo_db,
            document_id=doc_id,
            owner_id="u-sum-fo",
            chat_client=pq,
            fallback_model_name="gemini-3.5-flash-lite",
            fallback_chat_client=fq,
        )
    )
    assert pq.calls == 1
    assert fq.calls == 1
    assert q_res.model == "gemini-3.5-flash-lite"
    assert len(q_res.questions) == 2
    assert q_res.questions[0].question.endswith("?")
    stored_q = asyncio.run(
        mongo_db[SUGGESTED_QUESTIONS_COLLECTION].find({"document_id": doc_id}).to_list(length=10)
    )
    assert len(stored_q) == 2
    assert all(row["model_name"] == "gemini-3.5-flash-lite" for row in stored_q)
