"""Section 7 backend tests (Scenarios 1-16) for whole-document summarization reliability."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import status
import httpx
from langchain_core.messages import AIMessage
from pymongo.errors import PyMongoError
import pytest

from app.core.config import settings
from app.database.indexes import (
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENT_SUMMARIES_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from app.core.exceptions import AppException
from app.services.intelligence_utils import build_page_tagged_batches
from app.services.summary_service import summarize_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


class _RecordingSummaryClient:
    """Thread-safe / async-test deterministic Gemini double for summary pipelines."""

    def __init__(self, handler=None) -> None:
        self.calls: list[list] = []
        self.handler = handler

    def invoke(self, messages) -> AIMessage:
        self.calls.append(list(messages))
        idx = len(self.calls)
        payload = self.handler(messages, idx) if self.handler else {"summary": "Single batch summary."}
        if isinstance(payload, Exception):
            raise payload
        if isinstance(payload, str):
            return AIMessage(content=payload)
        return AIMessage(
            content=json.dumps(payload),
            usage_metadata={"input_tokens": 120, "output_tokens": 45, "total_tokens": 165},
        )


def _seed_summary_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    tmp_path: Path,
    pages: list[tuple[int, str]],
    owner_id: str = "summary-user-1",
    doc_id: str | None = None,
) -> str:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    target_id = doc_id or str(uuid4())
    stored = f"{target_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%summarytest")
    now = datetime.now(timezone.utc)
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": target_id,
                "owner_id": owner_id,
                "original_filename": "annual_report.pdf",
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
                    "document_id": target_id,
                    "owner_id": owner_id,
                    "page_number": pnum,
                    "content": text,
                    "char_count": len(text),
                }
                for pnum, text in pages
            ]
        )
    )
    return target_id


@pytest.fixture(autouse=True)
def _isolated_summary_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "FAISS_DIR", str(tmp_path / "faiss"))
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")
    yield


def test_1_single_batch_summary_generation(tmp_path: Path) -> None:
    """1. Single-batch document returns concise grounded summary and sets cached=False."""
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_summary_doc(
        mongo_db,
        tmp_path,
        pages=[(1, "Short document detailing Q1 revenue of $4.2M and 98% retention.")],
    )
    client = _RecordingSummaryClient(
        lambda _m, _i: {"summary": "Document reports $4.2M Q1 revenue and 98% retention [Page 1]."}
    )

    res = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            owner_id="summary-user-1",
            chat_client=client,
        )
    )
    assert len(client.calls) == 1
    assert res.cached is False
    assert "$4.2M" in res.summary
    assert res.summary_type == "brief"


def test_2_3_4_5_6_large_doc_oversized_pages_complete_coverage_and_hierarchical_reduce(
    tmp_path: Path,
) -> None:
    """2-6. Oversized pages, many pages, 100% page coverage, and multi-level hierarchical reduction."""
    mongo_db = InMemoryAsyncMongoDatabase()

    # 12 pages including 1 oversized page (> 500 chars) and 1 blank scanned page (#5)
    pages = [
        (i, f"Page {i} unique_marker_{i} methodology and metric {i * 10}%. " + ("findings " * 20))
        for i in range(1, 13)
    ]
    pages[4] = (5, "")  # Empty scanned page
    pages[6] = (7, ("Oversized page_7 unique_marker_7 analysis section. " * 25))  # ~1300 chars

    doc_id = _seed_summary_doc(mongo_db, tmp_path, pages=pages)

    # Verify build_page_tagged_batches splits oversized page 7 preserving [Page 7] on all pieces
    all_page_docs = asyncio.run(
        mongo_db[DOCUMENT_PAGES_COLLECTION].find({"document_id": doc_id}).to_list(length=20)
    )
    non_empty = [
        type("P", (), {"page_number": p["page_number"], "content": p["content"]})()
        for p in sorted(all_page_docs, key=lambda x: x["page_number"])
        if p["content"].strip()
    ]
    batches = build_page_tagged_batches(non_empty, max_chars_per_batch=500)
    assert len(batches) >= 8
    page7_batches = [b for b in batches if "[Page 7]" in b]
    assert len(page7_batches) >= 2
    for expected_pg in [1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12]:
        assert any(f"[Page {expected_pg}]" in b for b in batches)

    map_seen_prompts: list[str] = []
    intermediate_calls = 0
    final_reduce_calls = 0

    def hierarchical_handler(msgs, idx):
        nonlocal intermediate_calls, final_reduce_calls
        sys_txt = msgs[0].content
        human_txt = msgs[1].content
        if "Summarize this section" in sys_txt:
            map_seen_prompts.append(human_txt)
            # Emit intentionally ~320-char section summaries so total exceeds reduce_char_limit=600
            return {
                "section_summary": (
                    f"Map summary {idx}: preserved key metrics and conclusions " + ("detail " * 35)
                )
            }
        if "Consolidate multiple consecutive section summaries" in sys_txt:
            intermediate_calls += 1
            return {"section_summary": f"Intermediate consolidated group #{intermediate_calls}."}
        final_reduce_calls += 1
        return {"summary": "Final detailed multi-level synthesized summary covering Pages 1-12."}

    client = _RecordingSummaryClient(hierarchical_handler)
    res = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="detailed",
            owner_id="summary-user-1",
            batch_char_limit=500,
            reduce_char_limit=750,
            chat_client=client,
        )
    )

    assert len(map_seen_prompts) == len(batches)
    for expected_pg in [1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12]:
        assert any(f"[Page {expected_pg}]" in prompt for prompt in map_seen_prompts)
    assert intermediate_calls >= 2  # Multi-level hierarchical reduction executed
    assert final_reduce_calls == 1
    assert "Final detailed multi-level" in res.summary
    assert res.limitations_note is not None
    assert "1 of 12 pages" in res.limitations_note


def test_7_8_9_10_timeouts_deadline_exhaustion_fast_retry_and_no_slow_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """7-10. Slow timeout runs once (504), deadline exhaustion stops mid-map (504), fast error retries once."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_kw: None)
    import app.services.intelligence_utils as intel_mod
    import app.services.summary_service as sum_mod

    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_summary_doc(
        mongo_db,
        tmp_path,
        pages=[(1, "Page 1 content " * 40), (2, "Page 2 content " * 40), (3, "Page 3 content " * 40)],
    )

    # Scenario 7 & 10: Slow timeout (>= 10s) -> strictly 1 attempt -> 504, nothing persisted
    sim_clock = {"t": 100.0}
    monkeypatch.setattr(sum_mod.time, "monotonic", lambda: sim_clock["t"])
    monkeypatch.setattr(intel_mod.time, "monotonic", lambda: sim_clock["t"])
    monkeypatch.setattr(settings, "SUMMARY_REQUEST_DEADLINE_SECONDS", 90.0)

    def slow_timeout_handler(_msgs, _idx):
        sim_clock["t"] += 28.0
        return httpx.ReadTimeout("upstream slow read timeout")

    slow_client = _RecordingSummaryClient(slow_timeout_handler)
    with pytest.raises(AppException) as exc_slow:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="summary-user-1",
                batch_char_limit=10000,
                chat_client=slow_client,
            )
        )
    assert len(slow_client.calls) == 1
    assert exc_slow.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert len(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].docs) == 0

    # Scenario 8: Deadline exhausted after Batch 1 before Batch 2 starts -> 504 summary_timeout
    sim_clock["t"] = 200.0
    monkeypatch.setattr(settings, "SUMMARY_REQUEST_DEADLINE_SECONDS", 20.0)

    def deadline_exhaust_handler(_msgs, idx):
        sim_clock["t"] += 16.0  # Only 4.0s left (< 6.0s min required for Batch 2)
        return {"section_summary": f"Only batch {idx} ran."}

    dl_client = _RecordingSummaryClient(deadline_exhaust_handler)
    with pytest.raises(AppException) as exc_dl:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="detailed",
                owner_id="summary-user-1",
                batch_char_limit=600,
                chat_client=dl_client,
            )
        )
    assert len(dl_client.calls) == 1
    assert exc_dl.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT
    assert exc_dl.value.code == "summary_timeout"
    assert len(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].docs) == 0

    # Scenario 9: Fast transient timeout (< 10s) with plenty of deadline retries cleanly and succeeds
    sim_clock["t"] = 300.0
    monkeypatch.setattr(settings, "SUMMARY_REQUEST_DEADLINE_SECONDS", 90.0)

    def fast_retry_handler(_msgs, idx):
        if idx == 1:
            sim_clock["t"] += 0.3
            return httpx.ReadTimeout("brief socket blip")
        sim_clock["t"] += 0.5
        return {"summary": "Succeeded after fast transient retry."}

    fast_client = _RecordingSummaryClient(fast_retry_handler)
    res_ok = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="brief",
            owner_id="summary-user-1",
            batch_char_limit=10000,
            chat_client=fast_client,
        )
    )
    assert len(fast_client.calls) == 2
    assert "Succeeded after fast transient retry." in res_ok.summary


def test_11_12_invalid_json_and_empty_responses_do_not_retry_or_persist(
    tmp_path: Path,
) -> None:
    """11 & 12. Invalid JSON and empty Gemini responses fail immediately (502) and never save."""
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_summary_doc(mongo_db, tmp_path, pages=[(1, "Document payload text.")])

    bad_json_client = _RecordingSummaryClient(lambda _m, _i: "not valid json {oops")
    with pytest.raises(AppException) as exc_json:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="summary-user-1",
                chat_client=bad_json_client,
            )
        )
    assert len(bad_json_client.calls) == 1
    assert exc_json.value.status_code == status.HTTP_502_BAD_GATEWAY
    assert exc_json.value.code == "invalid_ai_response"

    empty_client = _RecordingSummaryClient(lambda _m, _i: {"summary": "   "})
    with pytest.raises(AppException) as exc_empty:
        asyncio.run(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="brief",
                owner_id="summary-user-1",
                chat_client=empty_client,
            )
        )
    assert len(empty_client.calls) == 1
    assert exc_empty.value.status_code == status.HTTP_502_BAD_GATEWAY
    assert exc_empty.value.code == "empty_ai_response"
    assert len(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].docs) == 0


def test_13_14_15_16_cache_stale_concurrency_and_mongo_persistence_failures(
    tmp_path: Path,
) -> None:
    """13-16. Cache hits, stale regeneration, concurrent lock deduplication, and MongoDB failure handling."""
    mongo_db = InMemoryAsyncMongoDatabase()
    doc_id = _seed_summary_doc(
        mongo_db,
        tmp_path,
        pages=[(1, "Original document content for summary concurrency test.")],
    )

    async def slow_concurrent_workflow():
        calls = {"count": 0}

        class SlowAsyncFriendlyClient:
            def invoke(self, _msgs) -> AIMessage:
                calls["count"] += 1
                # Small sync yield simulating Gemini call inside threadpool
                import time as _t

                _t.sleep(0.05)
                return AIMessage(content=json.dumps({"summary": f"Generated v{calls['count']}"}))

        client = SlowAsyncFriendlyClient()
        # 15) Fire two simultaneous requests for the exact same doc & summary_type
        r1, r2 = await asyncio.gather(
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="detailed",
                regenerate=False,
                owner_id="summary-user-1",
                chat_client=client,
            ),
            summarize_document(
                mongo_db=mongo_db,
                document_id=doc_id,
                summary_type="detailed",
                regenerate=False,
                owner_id="summary-user-1",
                chat_client=client,
            ),
        )
        return r1, r2, calls["count"]

    r1, r2, gen_count = asyncio.run(slow_concurrent_workflow())
    # Per-key lock ensures Gemini ran ONCE; the second request hit MongoDB cache!
    assert gen_count == 1
    assert {r1.cached, r2.cached} == {False, True}
    assert r1.summary == r2.summary == "Generated v1"

    # 13) Explicit cache hit
    spy_client = _RecordingSummaryClient(lambda _m, _i: {"summary": "Should not run"})
    r_cached = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="detailed",
            regenerate=False,
            owner_id="summary-user-1",
            chat_client=spy_client,
        )
    )
    assert r_cached.cached is True
    assert len(spy_client.calls) == 0

    # 14) Stale invalidation when document updates
    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].update_one(
            {"_id": doc_id},
            {
                "$set": {
                    "extracted_char_count": 999,
                    "updated_at": datetime.now(timezone.utc) + timedelta(seconds=5),
                }
            },
        )
    )
    refresh_client = _RecordingSummaryClient(lambda _m, _i: {"summary": "Refreshed v2"})
    r_stale = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="detailed",
            regenerate=False,
            owner_id="summary-user-1",
            chat_client=refresh_client,
        )
    )
    assert r_stale.cached is False
    assert r_stale.summary == "Refreshed v2"

    # 16) MongoDB persistence error returns clean 503 database_unavailable
    orig_col = mongo_db[DOCUMENT_SUMMARIES_COLLECTION]
    orig_update = orig_col.find_one_and_update

    async def failing_update(*_a, **_kw):
        raise PyMongoError("Simulated Atlas write failure")

    orig_col.find_one_and_update = failing_update  # type: ignore[method-assign]
    try:
        with pytest.raises(AppException) as exc_db:
            asyncio.run(
                summarize_document(
                    mongo_db=mongo_db,
                    document_id=doc_id,
                    summary_type="detailed",
                    regenerate=True,
                    owner_id="summary-user-1",
                    chat_client=_RecordingSummaryClient(lambda _m, _i: {"summary": "New"}),
                )
            )
        assert exc_db.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert exc_db.value.code == "database_unavailable"
    finally:
        orig_col.find_one_and_update = orig_update  # type: ignore[method-assign]
