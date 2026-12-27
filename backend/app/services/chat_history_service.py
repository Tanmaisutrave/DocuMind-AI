"""Asynchronous MongoDB persistent chat session and message history service."""

from datetime import datetime, timedelta, timezone
import logging
import os
import time
from typing import Any
from uuid import UUID

from fastapi import status
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.core.diagnostics import get_request_id
from app.core.exceptions import AppException
from app.database.indexes import CHAT_MESSAGES_COLLECTION, CHAT_SESSIONS_COLLECTION
from app.schemas.chat import (
    ChatMessageItem,
    ChatSessionDetailResponse,
    ChatSessionMessageResponse,
    ChatSessionSummary,
    CitationItem,
)
from app.services.rag_service import RagService

logger = logging.getLogger(__name__)

DEFAULT_SESSION_TITLE = "New Conversation"


def _new_chronological_uuid() -> str:
    """Generate a standard RFC 9562 UUIDv7 string that sorts chronologically by _id."""
    ts_ms = int(time.time() * 1000) & ((1 << 48) - 1)
    rand_bytes = bytearray(os.urandom(10))
    buf = bytearray(16)
    buf[0:6] = ts_ms.to_bytes(6, "big")
    buf[6] = 0x70 | (rand_bytes[0] & 0x0F)
    buf[7] = rand_bytes[1]
    buf[8] = 0x80 | (rand_bytes[2] & 0x3F)
    buf[9:16] = rand_bytes[3:10]
    return str(UUID(bytes=bytes(buf)))


def build_session_title_from_question(question: str, max_length: int = 60) -> str:
    """Derive a deterministic, concise conversation title from the first question."""
    cleaned = " ".join(question.split())
    if not cleaned:
        return DEFAULT_SESSION_TITLE
    if len(cleaned) <= max_length:
        return cleaned
    truncated = cleaned[: max_length - 3].rsplit(" ", 1)[0].strip()
    return f"{truncated or cleaned[: max_length - 3]}..."


def _parse_citations(raw_citations: Any) -> list[CitationItem]:
    if not isinstance(raw_citations, list):
        return []
    items: list[CitationItem] = []
    for entry in raw_citations:
        if isinstance(entry, dict):
            try:
                items.append(CitationItem(**entry))
            except (ValueError, TypeError):
                continue
    return items


def _to_message_item(msg_doc: dict[str, Any]) -> ChatMessageItem:
    role_val = "assistant" if msg_doc.get("role") == "assistant" else "user"
    return ChatMessageItem(
        id=str(msg_doc["_id"]),
        session_id=str(msg_doc["session_id"]),
        role=role_val,
        content=str(msg_doc.get("content") or ""),
        citations=_parse_citations(msg_doc.get("citations")),
        document_ids=[str(d) for d in (msg_doc.get("document_ids") or [])],
        model_name=msg_doc.get("model_name"),
        insufficient_context=bool(msg_doc.get("insufficient_context", False)),
        created_at=msg_doc["created_at"],
    )


def _to_session_summary(session_doc: dict[str, Any]) -> ChatSessionSummary:
    return ChatSessionSummary(
        id=str(session_doc["_id"]),
        title=str(session_doc.get("title") or DEFAULT_SESSION_TITLE),
        document_ids=[str(d) for d in (session_doc.get("document_ids") or [])],
        message_count=int(session_doc.get("message_count", 0)),
        last_message_preview=session_doc.get("last_message_preview"),
        created_at=session_doc["created_at"],
        updated_at=session_doc["updated_at"],
        last_activity_at=session_doc.get("last_activity_at") or session_doc["updated_at"],
    )


async def _get_owned_session_doc(
    mongo_db: AsyncDatabase,
    session_id: str,
    owner_id: str,
) -> dict[str, Any]:
    try:
        doc = await mongo_db[CHAT_SESSIONS_COLLECTION].find_one(
            {"_id": session_id, "owner_id": owner_id}
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc
    if doc is None:
        raise AppException(
            message=f"Chat session '{session_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="chat_session_not_found",
        )
    return doc


async def create_chat_session(
    mongo_db: AsyncDatabase,
    owner_id: str,
    title: str | None = None,
    document_ids: list[str] | None = None,
) -> ChatSessionSummary:
    """Create and persist a new MongoDB chat session owned strictly by `owner_id`."""
    now = datetime.now(timezone.utc)
    session_doc: dict[str, Any] = {
        "_id": _new_chronological_uuid(),
        "owner_id": owner_id,
        "title": title or DEFAULT_SESSION_TITLE,
        "document_ids": list(document_ids or []),
        "message_count": 0,
        "last_message_preview": None,
        "created_at": now,
        "updated_at": now,
        "last_activity_at": now,
    }
    try:
        await mongo_db[CHAT_SESSIONS_COLLECTION].insert_one(session_doc)
    except DuplicateKeyError as exc:
        raise AppException(
            message="A chat session with this identifier already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="duplicate_chat_session",
        ) from exc
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    return _to_session_summary(session_doc)


async def list_chat_sessions(
    mongo_db: AsyncDatabase,
    owner_id: str,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ChatSessionSummary], int]:
    """List paginated chat sessions owned by `owner_id`, ordered by updated_at descending."""
    flt = {"owner_id": owner_id}
    try:
        total = int(await mongo_db[CHAT_SESSIONS_COLLECTION].count_documents(flt))
        cursor = (
            mongo_db[CHAT_SESSIONS_COLLECTION]
            .find(flt)
            .sort([("updated_at", -1), ("created_at", -1)])
            .skip(offset)
            .limit(limit)
        )
        docs = await cursor.to_list(length=limit)
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    return [_to_session_summary(d) for d in docs], total


async def get_chat_session_detail(
    mongo_db: AsyncDatabase,
    session_id: str,
    owner_id: str,
    limit: int = 100,
    offset: int = 0,
) -> ChatSessionDetailResponse:
    """Return owned chat session metadata and bounded, paginated chronological messages."""
    session_doc = await _get_owned_session_doc(mongo_db, session_id, owner_id)
    msg_filter = {"owner_id": owner_id, "session_id": session_id}

    try:
        total_messages = int(
            await mongo_db[CHAT_MESSAGES_COLLECTION].count_documents(msg_filter)
        )
        cursor = (
            mongo_db[CHAT_MESSAGES_COLLECTION]
            .find(msg_filter)
            .sort([("created_at", 1), ("_id", 1)])
            .skip(offset)
            .limit(limit)
        )
        msg_docs = await cursor.to_list(length=limit)
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    return ChatSessionDetailResponse(
        session=_to_session_summary(session_doc),
        messages=[_to_message_item(m) for m in msg_docs],
        total_messages=total_messages,
        limit=limit,
        offset=offset,
    )


async def rename_chat_session(
    mongo_db: AsyncDatabase,
    session_id: str,
    owner_id: str,
    title: str,
) -> ChatSessionSummary:
    """Atomically rename an owned MongoDB chat session."""
    now = datetime.now(timezone.utc)
    try:
        updated = await mongo_db[CHAT_SESSIONS_COLLECTION].find_one_and_update(
            {"_id": session_id, "owner_id": owner_id},
            {
                "$set": {
                    "title": title,
                    "updated_at": now,
                    "last_activity_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if updated is None:
        raise AppException(
            message=f"Chat session '{session_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="chat_session_not_found",
        )
    return _to_session_summary(updated)


async def delete_chat_session(
    mongo_db: AsyncDatabase,
    session_id: str,
    owner_id: str,
) -> str:
    """Delete an owned chat session and explicitly cascade-delete its MongoDB messages."""
    await _get_owned_session_doc(mongo_db, session_id, owner_id)

    try:
        await mongo_db[CHAT_MESSAGES_COLLECTION].delete_many(
            {"session_id": session_id, "owner_id": owner_id}
        )
        del_result = await mongo_db[CHAT_SESSIONS_COLLECTION].delete_one(
            {"_id": session_id, "owner_id": owner_id}
        )
    except PyMongoError as exc:
        logger.error(
            "reconciliation_required operation=delete_chat_session session_id=%s error=%s",
            session_id,
            type(exc).__name__,
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if del_result.deleted_count == 0:
        raise AppException(
            message=f"Chat session '{session_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="chat_session_not_found",
        )
    return session_id


async def _compensate_delete_messages(
    mongo_db: AsyncDatabase,
    session_id: str,
    owner_id: str,
    message_ids: list[str],
    operation: str,
) -> None:
    if not message_ids:
        return
    try:
        await mongo_db[CHAT_MESSAGES_COLLECTION].delete_many(
            {"_id": {"$in": message_ids}, "owner_id": owner_id}
        )
    except PyMongoError as comp_exc:
        logger.error(
            "reconciliation_required operation=%s session_id=%s message_count=%d cleanup_error=%s",
            operation,
            session_id,
            len(message_ids),
            type(comp_exc).__name__,
        )


async def send_session_message(
    mongo_db: AsyncDatabase,
    session_id: str,
    owner_id: str,
    question: str,
    document_ids: list[str] | None,
    ask_all: bool,
    top_k: int | None,
    rag_service: RagService,
) -> ChatSessionMessageResponse:
    """Persist user question, run grounded MongoDB RAG, store reply, and update session atomically.

    Multi-collection MongoDB writes are non-transactional across standalone/single-doc writes,
    so failures during Gemini generation, assistant persistence, mid-flight session deletion, or
    session activity updates execute compensating message cleanup and safe reconciliation logging.
    """
    session_doc = await _get_owned_session_doc(mongo_db, session_id, owner_id)
    cleaned_question = question.strip()
    effective_ask_all = ask_all or not document_ids
    scope_doc_ids = [] if effective_ask_all else list(document_ids or [])

    user_ts = datetime.now(timezone.utc)
    user_msg_id = _new_chronological_uuid()
    user_msg_doc: dict[str, Any] = {
        "_id": user_msg_id,
        "session_id": session_id,
        "owner_id": owner_id,
        "role": "user",
        "content": cleaned_question,
        "citations": [],
        "document_ids": scope_doc_ids,
        "model_name": None,
        "insufficient_context": False,
        "created_at": user_ts,
    }

    mongo_started = time.monotonic()
    try:
        await mongo_db[CHAT_MESSAGES_COLLECTION].insert_one(user_msg_doc)
    except PyMongoError as exc:
        logger.warning(
            "chat_stage_failed request_id=%s stage=mongodb_persistence operation=insert_user_message "
            "app_code=database_unavailable exception_class=%s duration_ms=%.1f",
            get_request_id(),
            type(exc).__name__,
            (time.monotonic() - mongo_started) * 1000.0,
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    # Run RAG against authoritative MongoDB documents/chunks + FAISS + Gemini
    try:
        rag_result = await rag_service.answer_question(
            mongo_db=mongo_db,
            question=cleaned_question,
            owner_id=owner_id,
            document_ids=None if effective_ask_all else document_ids,
            ask_all=effective_ask_all,
            top_k=top_k,
        )
    except Exception:
        await _compensate_delete_messages(
            mongo_db,
            session_id,
            owner_id,
            [user_msg_id],
            operation="send_message_rag_failure",
        )
        raise

    # Guard against session deleted while Gemini/RAG was executing
    try:
        session_check = await mongo_db[CHAT_SESSIONS_COLLECTION].find_one(
            {"_id": session_id, "owner_id": owner_id},
            {"_id": 1, "title": 1, "message_count": 1, "document_ids": 1},
        )
    except PyMongoError as exc:
        await _compensate_delete_messages(
            mongo_db,
            session_id,
            owner_id,
            [user_msg_id],
            operation="send_message_session_recheck",
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if session_check is None:
        await _compensate_delete_messages(
            mongo_db,
            session_id,
            owner_id,
            [user_msg_id],
            operation="send_message_session_deleted_midflight",
        )
        raise AppException(
            message=f"Chat session '{session_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="chat_session_not_found",
        )

    citations_models = [
        CitationItem(
            document_id=c.document_id,
            original_filename=c.original_filename,
            page_number=c.page_number,
            chunk_id=c.chunk_id,
            relevant_excerpt=c.relevant_excerpt,
        )
        for c in rag_result.citations
    ]
    cited_doc_ids = list(dict.fromkeys(c.document_id for c in citations_models))

    # Ensure strictly monotonic BSON millisecond timestamp after user_ts
    assistant_ts = max(
        datetime.now(timezone.utc),
        user_ts + timedelta(milliseconds=1),
    )
    assistant_msg_id = _new_chronological_uuid()
    assistant_msg_doc: dict[str, Any] = {
        "_id": assistant_msg_id,
        "session_id": session_id,
        "owner_id": owner_id,
        "role": "assistant",
        "content": rag_result.answer,
        "citations": [c.model_dump() for c in citations_models],
        "document_ids": cited_doc_ids or scope_doc_ids,
        "model_name": rag_result.model,
        "insufficient_context": rag_result.insufficient_context,
        "created_at": assistant_ts,
    }

    mongo_assistant_started = time.monotonic()
    try:
        await mongo_db[CHAT_MESSAGES_COLLECTION].insert_one(assistant_msg_doc)
    except PyMongoError as exc:
        logger.warning(
            "chat_stage_failed request_id=%s stage=mongodb_persistence operation=insert_assistant_message "
            "app_code=database_unavailable exception_class=%s duration_ms=%.1f",
            get_request_id(),
            type(exc).__name__,
            (time.monotonic() - mongo_assistant_started) * 1000.0,
        )
        await _compensate_delete_messages(
            mongo_db,
            session_id,
            owner_id,
            [user_msg_id],
            operation="send_message_assistant_insert_failure",
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    # Atomically update session activity, count, preview, and initial title
    preview_raw = " ".join(rag_result.answer.split())
    preview = preview_raw[:120] + ("..." if len(preview_raw) > 120 else "")
    merged_scope = list(
        dict.fromkeys(
            [str(d) for d in (session_check.get("document_ids") or [])]
            + scope_doc_ids
            + cited_doc_ids
        )
    )

    update_fields: dict[str, Any] = {
        "updated_at": assistant_ts,
        "last_activity_at": assistant_ts,
        "last_message_preview": preview,
        "document_ids": merged_scope,
    }
    if (
        str(session_check.get("title") or session_doc.get("title")) == DEFAULT_SESSION_TITLE
        and int(session_check.get("message_count", 0)) == 0
    ):
        update_fields["title"] = build_session_title_from_question(cleaned_question)

    try:
        updated_session = await mongo_db[CHAT_SESSIONS_COLLECTION].find_one_and_update(
            {"_id": session_id, "owner_id": owner_id},
            {
                "$set": update_fields,
                "$inc": {"message_count": 2},
            },
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        logger.error(
            "reconciliation_required operation=update_session_activity session_id=%s error=%s",
            session_id,
            type(exc).__name__,
        )
        await _compensate_delete_messages(
            mongo_db,
            session_id,
            owner_id,
            [user_msg_id, assistant_msg_id],
            operation="send_message_session_update_failure",
        )
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if updated_session is None:
        await _compensate_delete_messages(
            mongo_db,
            session_id,
            owner_id,
            [user_msg_id, assistant_msg_id],
            operation="send_message_session_deleted_during_update",
        )
        raise AppException(
            message=f"Chat session '{session_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="chat_session_not_found",
        )

    return ChatSessionMessageResponse(
        session=_to_session_summary(updated_session),
        user_message=_to_message_item(user_msg_doc),
        assistant_message=_to_message_item(assistant_msg_doc),
        answer=rag_result.answer,
        citations=citations_models,
        retrieved_chunks_count=rag_result.retrieved_chunks_count,
        model=rag_result.model,
        insufficient_context=rag_result.insufficient_context,
    )
