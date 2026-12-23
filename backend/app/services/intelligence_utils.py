"""Shared helpers for document loading, page-tagged batching, and Gemini JSON calls."""

import json
import re
from typing import Any

from fastapi import status
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.core.exceptions import AppException
from app.models.document import Document, DocumentPage
from app.services.embedding_service import _is_transient_api_error
from app.services.rag_service import (
    ChatModelClient,
    _classify_chat_error,
    _extract_raw_content,
    create_gemini_chat_client,
)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL)
DEFAULT_BATCH_CHAR_LIMIT = 12000


def load_owned_document_with_pages(
    db: Session,
    document_id: str,
    owner_id: str = "default",
) -> tuple[Document, list[DocumentPage], str | None]:
    """Validate ownership and return non-empty extracted pages plus any extraction limitation note."""
    stmt = (
        select(Document)
        .options(selectinload(Document.pages))
        .where(Document.id == document_id, Document.owner_id == owner_id)
    )
    document = db.execute(stmt).scalar_one_or_none()
    if document is None:
        raise AppException(
            message=f"Document '{document_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="document_not_found",
        )

    if document.processing_status == "failed" or not document.pages:
        raise AppException(
            message="Document has no extracted text available for AI analysis.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="unreadable_document",
        )

    non_empty_pages = [
        page for page in sorted(document.pages, key=lambda p: p.page_number)
        if (page.content or "").strip()
    ]
    if not non_empty_pages:
        raise AppException(
            message="Document pages contain no extractable text.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="unreadable_document",
        )

    empty_count = len(document.pages) - len(non_empty_pages)
    limitations_note: str | None = None
    if empty_count > 0:
        limitations_note = (
            f"Text extraction was incomplete: {empty_count} of {len(document.pages)} "
            f"pages contained no extractable text (possibly scanned images or blank pages)."
        )

    return document, non_empty_pages, limitations_note


def build_page_tagged_batches(
    pages: list[DocumentPage],
    max_chars_per_batch: int = DEFAULT_BATCH_CHAR_LIMIT,
) -> list[str]:
    """Group [Page N] text blocks into token-safe batches without dropping pages."""
    batches: list[str] = []
    current_parts: list[str] = []
    current_len = 0

    for page in pages:
        safe_content = page.content.replace("</source>", "&lt;/source&gt;").strip()
        tagged = f"[Page {page.page_number}]\n{safe_content}"

        if len(tagged) > max_chars_per_batch:
            if current_parts:
                batches.append("\n\n".join(current_parts))
                current_parts = []
                current_len = 0
            # Split oversized single page cleanly across sub-batches keeping its page header
            step = max(1000, max_chars_per_batch - 128)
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
) -> tuple[ChatModelClient, str]:
    """Resolve chat client and active model identifier."""
    active_model = (model_name or settings.GEMINI_CHAT_MODEL).strip()
    if chat_client is not None:
        return chat_client, active_model
    return create_gemini_chat_client(active_model), active_model


@retry(
    retry=retry_if_exception(_is_transient_api_error),
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
def _invoke_with_retry(
    client: ChatModelClient,
    system_prompt: str,
    human_prompt: str,
) -> Any:
    return client.invoke(
        [
            SystemMessage(content=system_prompt),
            HumanMessage(content=human_prompt),
        ]
    )


def invoke_gemini_json(
    client: ChatModelClient,
    system_prompt: str,
    human_prompt: str,
) -> dict[str, Any]:
    """Call Gemini with retry handling and parse a JSON object response."""
    try:
        raw_response = _invoke_with_retry(client, system_prompt, human_prompt)
    except AppException:
        raise
    except Exception as exc:
        raise _classify_chat_error(exc) from exc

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
