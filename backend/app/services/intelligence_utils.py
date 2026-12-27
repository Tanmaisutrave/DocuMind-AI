"""Shared MongoDB helpers for document loading, page-tagged batching, and Gemini JSON calls."""

from datetime import datetime, timezone
import json
import logging
import re
import time
from typing import Any, Sequence

from fastapi import status
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pymongo.asynchronous.database import AsyncDatabase
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.diagnostics import get_request_id
from app.core.exceptions import AppException
from app.services.document_service import (
    DocumentPageRecord,
    DocumentRecord,
    get_document_with_pages,
)
from app.services.rag_service import (
    ChatModelClient,
    _classify_chat_error,
    _extract_raw_content,
    create_gemini_chat_client,
    run_gemini_call_with_retry,
)

logger = logging.getLogger(__name__)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL)
DEFAULT_BATCH_CHAR_LIMIT = 9000


def _to_utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def is_cache_stale_for_document(cached_doc: dict[str, Any], document: DocumentRecord) -> bool:
    """Detect whether cached AI artifacts predate document reprocessing or text updates."""
    cached_chars = cached_doc.get("source_char_count")
    if cached_chars is not None and int(cached_chars) != document.extracted_char_count:
        return True

    cached_doc_updated = cached_doc.get("document_updated_at")
    if isinstance(cached_doc_updated, datetime):
        cached_utc = _to_utc_datetime(cached_doc_updated)
        doc_utc = _to_utc_datetime(document.updated_at)
        # Account for MongoDB BSON millisecond timestamp precision truncation
        if abs((cached_utc - doc_utc).total_seconds()) > 0.002:
            return True

    return False


async def load_owned_document_with_pages(
    mongo_db: AsyncDatabase,
    document_id: str,
    owner_id: str,
) -> tuple[DocumentRecord, list[DocumentPageRecord], str | None]:
    """Validate ownership in MongoDB and return non-empty pages plus extraction notes."""
    document, pages = await get_document_with_pages(
        mongo_db=mongo_db,
        document_id=document_id,
        owner_id=owner_id,
    )

    if document.processing_status == "failed" or not pages:
        raise AppException(
            message="Document has no extracted text available for AI analysis.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="unreadable_document",
        )

    non_empty_pages = [
        page
        for page in sorted(pages, key=lambda p: p.page_number)
        if (page.content or "").strip()
    ]
    if not non_empty_pages:
        raise AppException(
            message="Document pages contain no extractable text.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="unreadable_document",
        )

    empty_count = len(pages) - len(non_empty_pages)
    limitations_note: str | None = None
    if empty_count > 0:
        limitations_note = (
            f"Text extraction was incomplete: {empty_count} of {len(pages)} "
            f"pages contained no extractable text (possibly scanned images or blank pages)."
        )

    return document, non_empty_pages, limitations_note


def build_page_tagged_batches(
    pages: Sequence[DocumentPageRecord | Any],
    max_chars_per_batch: int = DEFAULT_BATCH_CHAR_LIMIT,
) -> list[str]:
    """Group [Page N] text blocks into token-safe batches without dropping pages."""
    batches: list[str] = []
    current_parts: list[str] = []
    current_len = 0

    for page in pages:
        safe_content = str(page.content or "").replace("</source>", "&lt;/source&gt;").strip()
        tagged = f"[Page {page.page_number}]\n{safe_content}"

        if len(tagged) > max_chars_per_batch:
            if current_parts:
                batches.append("\n\n".join(current_parts))
                current_parts = []
                current_len = 0
            # Split oversized single page cleanly across sub-batches keeping its page header
            step = max(200, max_chars_per_batch - 128)
            for offset in range(0, len(safe_content), step):
                chunk_text = safe_content[offset : offset + step]
                batches.append(f"[Page {page.page_number}]\n{chunk_text}")
            continue

        if current_parts and (current_len + len(tagged) + 2 > max_chars_per_batch):
            batches.append("\n\n".join(current_parts))
            current_parts = [tagged]
            current_len = len(tagged)
        else:
            current_parts.append(tagged)
            current_len += len(tagged) + 2

    if current_parts:
        batches.append("\n\n".join(current_parts))

    return batches


def get_or_create_chat_client(
    chat_client: ChatModelClient | None = None,
    model_name: str | None = None,
    max_output_tokens: int | None = None,
    request_timeout: float | None = None,
    thinking_level: str | None = None,
) -> tuple[ChatModelClient, str]:
    """Resolve chat client and active model identifier."""
    active_model = (model_name or settings.GEMINI_CHAT_MODEL).strip()
    if chat_client is not None:
        return chat_client, active_model
    resolved_tokens = (
        max_output_tokens
        if max_output_tokens is not None
        else settings.GEMINI_MAX_OUTPUT_TOKENS
    )
    resolved_timeout = 45.0 if request_timeout is None else float(request_timeout)
    resolved_thinking = (
        thinking_level
        if thinking_level is not None
        else settings.GEMINI_THINKING_LEVEL
    )
    return (
        create_gemini_chat_client(
            model_name=active_model,
            max_output_tokens=resolved_tokens,
            request_timeout=resolved_timeout,
            thinking_level=resolved_thinking,
        ),
        active_model,
    )


def _invoke_with_retry(
    client: ChatModelClient,
    system_prompt: str,
    human_prompt: str,
    deadline_at: float | None = None,
    per_call_timeout_seconds: float | None = None,
    max_attempts: int | None = None,
    operation: str = "intelligence_json",
    stage: str = "intelligence",
    batch_index: int | None = None,
    batch_count: int | None = None,
    model_name: str | None = None,
) -> Any:
    """Execute a Gemini JSON request through the shared deadline-aware retry runner."""
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=human_prompt),
    ]
    resolved_model = (
        model_name
        or getattr(client, "model", None)
        or settings.GEMINI_CHAT_MODEL
    )
    resolved_max_attempts = max(
        1,
        int(max_attempts if max_attempts is not None else (2 if deadline_at is not None else 4)),
    )
    configured_timeout = (
        float(per_call_timeout_seconds)
        if per_call_timeout_seconds is not None
        else (
            settings.SUMMARY_PER_CALL_TIMEOUT_SECONDS
            if deadline_at is not None
            else None
        )
    )

    def _call_once(effective_timeout: float | None) -> Any:
        if effective_timeout is not None and isinstance(client, ChatGoogleGenerativeAI):
            return client.invoke(messages, timeout=effective_timeout)
        return client.invoke(messages)

    return run_gemini_call_with_retry(
        invoke_fn=_call_once,
        model_name=resolved_model,
        stage=stage,
        operation=operation,
        max_attempts=resolved_max_attempts,
        deadline_at=deadline_at,
        per_call_timeout_seconds=configured_timeout,
        min_call_timeout_seconds=4.0,
        min_retry_call_budget_seconds=6.0,
        slow_timeout_threshold_seconds=10.0,
        slow_timeout_min_remaining_seconds=15.0,
        max_retry_wait_seconds=10.0,
        batch_index=batch_index,
        batch_count=batch_count,
        attempt_log_prefix="gemini_intelligence",
    )


def invoke_gemini_json(
    client: ChatModelClient,
    system_prompt: str,
    human_prompt: str,
    *,
    deadline_at: float | None = None,
    per_call_timeout_seconds: float | None = None,
    max_attempts: int | None = None,
    operation: str = "intelligence_json",
    stage: str = "intelligence",
    batch_index: int | None = None,
    batch_count: int | None = None,
    model_name: str | None = None,
) -> dict[str, Any]:
    """Call Gemini synchronously with deadline-aware retry handling and parse JSON."""
    started = time.monotonic()
    try:
        raw_response = _invoke_with_retry(
            client,
            system_prompt,
            human_prompt,
            deadline_at=deadline_at,
            per_call_timeout_seconds=per_call_timeout_seconds,
            max_attempts=max_attempts,
            operation=operation,
            stage=stage,
            batch_index=batch_index,
            batch_count=batch_count,
            model_name=model_name,
        )
    except AppException:
        raise
    except Exception as exc:
        raise _classify_chat_error(
            exc,
            context={
                "request_id": get_request_id(),
                "stage": stage,
                "operation": operation,
                "model": model_name or getattr(client, "model", None) or settings.GEMINI_CHAT_MODEL,
                "duration_ms": (time.monotonic() - started) * 1000.0,
            },
        ) from exc

    raw_text = _extract_raw_content(raw_response).strip()
    fence_match = _JSON_FENCE_RE.search(raw_text)
    candidate = fence_match.group(1) if fence_match else raw_text

    try:
        parsed = json.loads(candidate)
    except ValueError as exc:
        raise AppException(
            message="Gemini returned a non-JSON response for structured analysis.",
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="invalid_ai_response",
        ) from exc

    if not isinstance(parsed, dict):
        raise AppException(
            message="Gemini returned an unexpected JSON structure.",
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="invalid_ai_response",
        )
    return parsed


async def invoke_gemini_json_async(
    client: ChatModelClient,
    system_prompt: str,
    human_prompt: str,
    *,
    deadline_at: float | None = None,
    per_call_timeout_seconds: float | None = None,
    max_attempts: int | None = None,
    operation: str = "intelligence_json",
    stage: str = "intelligence",
    batch_index: int | None = None,
    batch_count: int | None = None,
    model_name: str | None = None,
) -> dict[str, Any]:
    """Run Gemini JSON invocation off the FastAPI async event loop."""
    return await run_in_threadpool(
        lambda: invoke_gemini_json(
            client,
            system_prompt,
            human_prompt,
            deadline_at=deadline_at,
            per_call_timeout_seconds=per_call_timeout_seconds,
            max_attempts=max_attempts,
            operation=operation,
            stage=stage,
            batch_index=batch_index,
            batch_count=batch_count,
            model_name=model_name,
        )
    )
