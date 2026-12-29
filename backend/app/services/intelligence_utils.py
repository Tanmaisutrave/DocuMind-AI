"""Shared MongoDB helpers for document loading, page-tagged batching, and Gemini JSON calls."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import math
import re
import threading
import time
from typing import Any, Sequence

from fastapi import status
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pymongo.asynchronous.database import AsyncDatabase
from starlette.concurrency import run_in_threadpool
import tenacity.nap

from app.core.config import settings
from app.core.diagnostics import get_request_id
from app.core.exceptions import AppException
from app.services.document_service import (
    DocumentPageRecord,
    DocumentRecord,
    get_document_with_pages,
)
from app.services.embedding_service import (
    _is_transient_api_error,
    _parse_retry_delay_seconds,
    is_daily_quota_exhausted,
)
from app.services.rag_service import (
    ChatModelClient,
    _classify_chat_error,
    _extract_raw_content,
    _map_chat_error_and_diag,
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
    active_model = (
        model_name
        or settings.SUMMARY_CHAT_MODEL
        or settings.GEMINI_CHAT_MODEL
    ).strip()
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


@dataclass
class IntelligenceExecutionContext:
    """Per-request isolated primary/fallback model state for summary, insights, and questions."""

    primary_client: ChatModelClient
    primary_model: str
    fallback_model: str | None = None
    fallback_client: ChatModelClient | None = None
    max_output_tokens: int | None = None
    request_timeout: float = 45.0
    thinking_level: str | None = None
    sticky_fallback: bool = False
    fallback_used: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @property
    def has_fallback(self) -> bool:
        return bool(self.fallback_model or self.fallback_client is not None)

    @property
    def active_model(self) -> str:
        if self.fallback_used and self.fallback_model:
            return self.fallback_model
        return self.primary_model

    def get_fallback_client(self) -> ChatModelClient | None:
        if not self.has_fallback:
            return None
        with self._lock:
            if self.fallback_client is None and self.fallback_model:
                resolved_tokens = (
                    self.max_output_tokens
                    if self.max_output_tokens is not None
                    else settings.GEMINI_MAX_OUTPUT_TOKENS
                )
                resolved_thinking = (
                    self.thinking_level
                    if self.thinking_level is not None
                    else settings.GEMINI_THINKING_LEVEL
                )
                self.fallback_client = create_gemini_chat_client(
                    model_name=self.fallback_model,
                    max_output_tokens=resolved_tokens,
                    request_timeout=self.request_timeout,
                    thinking_level=resolved_thinking,
                )
            return self.fallback_client


def create_intelligence_execution_context(
    *,
    chat_client: ChatModelClient | None = None,
    model_name: str | None = None,
    fallback_chat_client: ChatModelClient | None = None,
    fallback_model_name: str | None = None,
    max_output_tokens: int | None = None,
    request_timeout: float | None = None,
    thinking_level: str | None = None,
) -> IntelligenceExecutionContext:
    """Create an isolated per-request primary/fallback context without mutating shared clients."""
    resolved_timeout = (
        float(settings.SUMMARY_PER_CALL_TIMEOUT_SECONDS)
        if request_timeout is None
        else float(request_timeout)
    )
    resolved_thinking = (
        settings.SUMMARY_THINKING_LEVEL
        if thinking_level is None
        else thinking_level
    )
    primary_client, primary_model = get_or_create_chat_client(
        chat_client=chat_client,
        model_name=model_name,
        max_output_tokens=max_output_tokens,
        request_timeout=resolved_timeout,
        thinking_level=resolved_thinking,
    )

    # Preserve single-client unit-test behavior when an injected chat_client is passed without
    # specifying fallback_chat_client or fallback_model_name.
    if (
        chat_client is not None
        and fallback_chat_client is None
        and fallback_model_name is None
    ):
        resolved_fallback: str | None = None
    else:
        raw_fb = (
            fallback_model_name
            if fallback_model_name is not None
            else settings.SUMMARY_FALLBACK_MODEL
        )
        cleaned_fb = (raw_fb or "").strip() or None
        if cleaned_fb == primary_model and fallback_chat_client is None:
            cleaned_fb = None
        if cleaned_fb is None and fallback_chat_client is not None:
            cleaned_fb = (
                getattr(fallback_chat_client, "model", None)
                or settings.SUMMARY_FALLBACK_MODEL
                or "gemini-summary-fallback"
            )
        resolved_fallback = cleaned_fb

    return IntelligenceExecutionContext(
        primary_client=primary_client,
        primary_model=primary_model,
        fallback_model=resolved_fallback,
        fallback_client=fallback_chat_client,
        max_output_tokens=max_output_tokens,
        request_timeout=resolved_timeout,
        thinking_level=resolved_thinking,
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
    model_role: str | None = None,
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
        min_retry_call_budget_seconds=6.0,
        slow_timeout_threshold_seconds=10.0,
        slow_timeout_min_remaining_seconds=15.0,
        max_retry_wait_seconds=10.0,
        batch_index=batch_index,
        batch_count=batch_count,
        attempt_log_prefix="gemini_intelligence",
        model_role=model_role,
    )


def _parse_json_dict(raw_response: Any) -> dict[str, Any]:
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


def _invoke_with_failover(
    ctx: IntelligenceExecutionContext,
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
) -> tuple[dict[str, Any], str]:
    """Run primary model with bounded failover to SUMMARY_FALLBACK_MODEL on retryable errors."""
    req_id = get_request_id()
    resolved_max_attempts = max(
        1,
        int(max_attempts if max_attempts is not None else settings.SUMMARY_MAX_RETRY_ATTEMPTS),
    )

    if ctx.sticky_fallback and ctx.has_fallback:
        fb_client = ctx.get_fallback_client()
        fb_model = ctx.fallback_model or ctx.primary_model
        if fb_client is not None:
            fb_raw = _invoke_with_retry(
                fb_client,
                system_prompt,
                human_prompt,
                deadline_at=deadline_at,
                per_call_timeout_seconds=per_call_timeout_seconds,
                max_attempts=min(2, resolved_max_attempts),
                operation=operation,
                stage=stage,
                batch_index=batch_index,
                batch_count=batch_count,
                model_name=fb_model,
                model_role="fallback",
            )
            return _parse_json_dict(fb_raw), fb_model

    if not ctx.has_fallback:
        raw_response = _invoke_with_retry(
            ctx.primary_client,
            system_prompt,
            human_prompt,
            deadline_at=deadline_at,
            per_call_timeout_seconds=per_call_timeout_seconds,
            max_attempts=resolved_max_attempts,
            operation=operation,
            stage=stage,
            batch_index=batch_index,
            batch_count=batch_count,
            model_name=ctx.primary_model,
            model_role="primary",
        )
        return _parse_json_dict(raw_response), ctx.primary_model

    try:
        raw_response = _invoke_with_retry(
            ctx.primary_client,
            system_prompt,
            human_prompt,
            deadline_at=deadline_at,
            per_call_timeout_seconds=per_call_timeout_seconds,
            max_attempts=1,
            operation=operation,
            stage=stage,
            batch_index=batch_index,
            batch_count=batch_count,
            model_name=ctx.primary_model,
            model_role="primary",
        )
        return _parse_json_dict(raw_response), ctx.primary_model
    except AppException:
        raise
    except Exception as primary_exc:
        mapped_primary, primary_diag = _map_chat_error_and_diag(
            primary_exc,
            context={"model": ctx.primary_model, "operation": operation},
        )
        if (
            is_daily_quota_exhausted(primary_diag)
            or mapped_primary.code in ("chat_auth_failed", "chat_invalid_request")
            or not _is_transient_api_error(primary_exc)
        ):
            raise

        fb_model = ctx.fallback_model or ctx.primary_model
        provider_delay: float | None = None
        raw_delay = primary_diag.get("retry_delay")
        raw_retry_after = primary_diag.get("retry_after_seconds")
        if (
            isinstance(raw_retry_after, (int, float))
            and not isinstance(raw_retry_after, bool)
            and math.isfinite(float(raw_retry_after))
            and float(raw_retry_after) > 0.0
        ):
            provider_delay = float(raw_retry_after)
        elif raw_delay is not None:
            provider_delay = _parse_retry_delay_seconds(raw_delay)

        wait_s = (
            provider_delay
            if (provider_delay is not None and math.isfinite(provider_delay) and provider_delay > 0.0)
            else 0.0
        )
        reserve = 1.0
        min_fallback_budget = (
            15.0 if mapped_primary.code == "chat_timeout" else 6.0
        )

        if deadline_at is not None:
            remaining_now = deadline_at - time.monotonic()
            usable_remaining = remaining_now - wait_s - reserve
            if usable_remaining < min_fallback_budget or (remaining_now - wait_s) <= 2.0:
                logger.warning(
                    "intelligence_fallback_skipped request_id=%s stage=%s operation=%s "
                    "primary_model=%s fallback_model=%s reason=insufficient_deadline "
                    "trigger_category=%s app_code=%s remaining_deadline_s=%.2f required_budget_s=%.2f",
                    req_id,
                    stage,
                    operation,
                    ctx.primary_model,
                    fb_model,
                    primary_diag.get("error_category", "unknown"),
                    mapped_primary.code,
                    remaining_now,
                    wait_s + min_fallback_budget + reserve,
                )
                raise

        if wait_s > 0.0:
            tenacity.nap.sleep(wait_s)

        remaining_before_fb = (
            (deadline_at - time.monotonic()) if deadline_at is not None else None
        )
        logger.warning(
            "intelligence_fallback_activated request_id=%s goog_request_id=%s stage=%s operation=%s "
            "primary_model=%s fallback_model=%s trigger_category=%s app_code=%s "
            "http_status=%s rpc_status=%s delay_seconds=%.2f remaining_deadline_s=%s",
            req_id,
            primary_diag.get("goog_request_id") or "none",
            stage,
            operation,
            ctx.primary_model,
            fb_model,
            primary_diag.get("error_category", "unknown"),
            mapped_primary.code,
            primary_diag["http_status"] if primary_diag["http_status"] is not None else "unknown",
            primary_diag["rpc_status"] or "unknown",
            wait_s,
            f"{remaining_before_fb:.2f}" if remaining_before_fb is not None else "none",
        )

        fb_client = ctx.get_fallback_client()
        if fb_client is None:
            raise

        ctx.sticky_fallback = True
        ctx.fallback_used = True
        fb_started = time.monotonic()
        try:
            fb_raw = _invoke_with_retry(
                fb_client,
                system_prompt,
                human_prompt,
                deadline_at=deadline_at,
                per_call_timeout_seconds=per_call_timeout_seconds,
                max_attempts=min(2, resolved_max_attempts),
                operation=operation,
                stage=stage,
                batch_index=batch_index,
                batch_count=batch_count,
                model_name=fb_model,
                model_role="fallback",
            )
            return _parse_json_dict(fb_raw), fb_model
        except AppException:
            raise
        except Exception as fallback_exc:
            classified_fb = _classify_chat_error(
                fallback_exc,
                context={
                    "request_id": req_id,
                    "stage": stage,
                    "operation": f"{operation}_fallback",
                    "model": fb_model,
                    "duration_ms": (time.monotonic() - fb_started) * 1000.0,
                },
            )
            if classified_fb.code == "chat_upstream_unavailable":
                raise AppException(
                    message="Gemini AI providers are temporarily unavailable due to high upstream demand. Please retry shortly.",
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    code="chat_upstream_unavailable",
                ) from fallback_exc
            if classified_fb.code == "chat_invalid_request":
                raise AppException(
                    message=f"Configured fallback Gemini model '{fb_model}' is unavailable or invalid.",
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    code="chat_invalid_request",
                ) from fallback_exc
            raise classified_fb from fallback_exc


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

    return _parse_json_dict(raw_response)


async def invoke_gemini_intelligence_json_async(
    ctx: IntelligenceExecutionContext,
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
) -> tuple[dict[str, Any], str]:
    """Run Gemini JSON intelligence call with isolated summary/insights failover off the event loop."""
    def _run() -> tuple[dict[str, Any], str]:
        started = time.monotonic()
        try:
            return _invoke_with_failover(
                ctx,
                system_prompt,
                human_prompt,
                deadline_at=deadline_at,
                per_call_timeout_seconds=per_call_timeout_seconds,
                max_attempts=max_attempts,
                operation=operation,
                stage=stage,
                batch_index=batch_index,
                batch_count=batch_count,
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
                    "model": ctx.active_model,
                    "duration_ms": (time.monotonic() - started) * 1000.0,
                },
            ) from exc

    return await run_in_threadpool(_run)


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
