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
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)
import tenacity.nap
from tenacity.stop import stop_base

from app.core.config import settings
from app.core.diagnostics import get_request_id
from app.core.exceptions import AppException
from app.services.document_service import (
    DocumentPageRecord,
    DocumentRecord,
    get_document_with_pages,
)
from app.services.embedding_service import (
    GoogleDirectedRetryWait,
    _StopWhenDeadlineInsufficient,
    _exception_chain_has_timeout,
    _is_transient_api_error,
)
from app.services.rag_service import (
    ChatModelClient,
    _classify_chat_error,
    _extract_raw_content,
    _extract_safe_token_counts,
    _map_chat_error_and_diag,
    create_gemini_chat_client,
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
    """Execute a Gemini JSON request with optional shared deadline and safe diagnostics."""
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=human_prompt),
    ]
    resolved_model = (
        model_name
        or getattr(client, "model", None)
        or settings.GEMINI_CHAT_MODEL
    )
    req_id = get_request_id()
    resolved_max_attempts = max(
        1,
        int(max_attempts if max_attempts is not None else (2 if deadline_at is not None else 4)),
    )
    attempt_counter = 0
    last_attempt_duration_s = 0.0

    def _invoke_attempt() -> Any:
        nonlocal attempt_counter, last_attempt_duration_s
        attempt_counter += 1
        remaining_before = (
            (deadline_at - time.monotonic()) if deadline_at is not None else None
        )
        effective_timeout: float | None = None
        if remaining_before is not None:
            if remaining_before <= 2.0:
                raise TimeoutError("Summary deadline exhausted before Gemini attempt.")
            configured_call_timeout = float(
                per_call_timeout_seconds
                if per_call_timeout_seconds is not None
                else settings.SUMMARY_PER_CALL_TIMEOUT_SECONDS
            )
            effective_timeout = max(
                4.0,
                min(configured_call_timeout, remaining_before - 1.0),
            )
        elif per_call_timeout_seconds is not None:
            effective_timeout = float(per_call_timeout_seconds)

        started = time.monotonic()
        try:
            if effective_timeout is not None and isinstance(client, ChatGoogleGenerativeAI):
                result = client.invoke(messages, timeout=effective_timeout)
            else:
                result = client.invoke(messages)
        except Exception as exc:
            attempt_s = time.monotonic() - started
            last_attempt_duration_s = attempt_s
            remaining_after = (
                (deadline_at - time.monotonic()) if deadline_at is not None else None
            )
            mapped_exc, diag = _map_chat_error_and_diag(
                exc,
                context={"model": resolved_model, "operation": operation},
            )
            logger.info(
                "gemini_intelligence_attempt_failed request_id=%s stage=%s operation=%s "
                "batch=%s/%s attempt=%s model=%s effective_timeout_s=%s "
                "remaining_deadline_s=%s duration_ms=%.1f exception_class=%s "
                "http_status=%s rpc_status=%s error_category=%s app_code=%s",
                req_id,
                stage,
                operation,
                batch_index if batch_index is not None else "-",
                batch_count if batch_count is not None else "-",
                attempt_counter,
                resolved_model,
                f"{effective_timeout:.1f}" if effective_timeout is not None else "default",
                f"{remaining_after:.2f}" if remaining_after is not None else "none",
                attempt_s * 1000.0,
                type(exc).__name__,
                diag["http_status"] if diag["http_status"] is not None else "unknown",
                diag["rpc_status"] or "unknown",
                diag.get("error_category", "unknown"),
                mapped_exc.code,
            )
            raise

        attempt_s = time.monotonic() - started
        last_attempt_duration_s = attempt_s
        remaining_after = (
            (deadline_at - time.monotonic()) if deadline_at is not None else None
        )
        in_tok, out_tok, _reason = _extract_safe_token_counts(result)
        logger.info(
            "gemini_intelligence_attempt_succeeded request_id=%s stage=%s operation=%s "
            "batch=%s/%s attempt=%s model=%s effective_timeout_s=%s "
            "remaining_deadline_s=%s duration_ms=%.1f input_tokens=%s output_tokens=%s",
            req_id,
            stage,
            operation,
            batch_index if batch_index is not None else "-",
            batch_count if batch_count is not None else "-",
            attempt_counter,
            resolved_model,
            f"{effective_timeout:.1f}" if effective_timeout is not None else "default",
            f"{remaining_after:.2f}" if remaining_after is not None else "none",
            attempt_s * 1000.0,
            in_tok if in_tok is not None else "unknown",
            out_tok if out_tok is not None else "unknown",
        )
        return result

    if deadline_at is None:
        retrying = Retrying(
            retry=retry_if_exception(_is_transient_api_error),
            stop=stop_after_attempt(resolved_max_attempts),
            wait=wait_exponential(multiplier=1, min=1, max=8),
            sleep=tenacity.nap.sleep,
            reraise=True,
        )
        return retrying(_invoke_attempt)

    wait_strategy = GoogleDirectedRetryWait(max_wait_seconds=10.0)

    class _StopIntelligenceOnSlowTimeout(stop_base):
        def __call__(self, retry_state: RetryCallState) -> bool:
            exc = retry_state.outcome.exception() if retry_state.outcome else None
            remaining = deadline_at - time.monotonic()
            if exc is not None and _exception_chain_has_timeout(exc):
                if last_attempt_duration_s >= 10.0 or remaining < 15.0:
                    return True
            return False

    stop_strategy = (
        stop_after_attempt(resolved_max_attempts)
        | _StopIntelligenceOnSlowTimeout()
        | _StopWhenDeadlineInsufficient(
            deadline_at=deadline_at,
            wait_strategy=wait_strategy,
            min_call_budget_seconds=6.0,
        )
    )
    retrying = Retrying(
        retry=retry_if_exception(_is_transient_api_error),
        stop=stop_strategy,
        wait=wait_strategy,
        sleep=tenacity.nap.sleep,
        reraise=True,
    )
    return retrying(_invoke_attempt)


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
