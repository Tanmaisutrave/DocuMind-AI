"""Persistent chat session and message history service."""

from datetime import datetime, timezone
import json

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException
from app.models.chat import ChatMessage, ChatSession
from app.schemas.chat import (
    ChatMessageItem,
    ChatSessionDetailResponse,
    ChatSessionMessageResponse,
    ChatSessionSummary,
    CitationItem,
)
from app.services.rag_service import RagService

DEFAULT_SESSION_TITLE = "New Conversation"


def build_session_title_from_question(question: str, max_length: int = 60) -> str:
    """Derive a deterministic, concise conversation title from the first question."""
    cleaned = " ".join(question.split())
    if not cleaned:
        return DEFAULT_SESSION_TITLE
    if len(cleaned) <= max_length:
        return cleaned
    truncated = cleaned[: max_length - 3].rsplit(" ", 1)[0].strip()
    return f"{truncated or cleaned[: max_length - 3]}..."


def _parse_citations_json(raw_json: str | None) -> list[CitationItem]:
    if not raw_json:
        return []
    try:
        loaded = json.loads(raw_json)
        if not isinstance(loaded, list):
            return []
        return [CitationItem(**item) for item in loaded if isinstance(item, dict)]
    except (ValueError, TypeError):
        return []


def _to_message_item(msg: ChatMessage) -> ChatMessageItem:
    role_val = "assistant" if msg.role == "assistant" else "user"
    return ChatMessageItem(
        id=msg.id,
        session_id=msg.session_id,
        role=role_val,
        content=msg.content,
        citations=_parse_citations_json(msg.citations_json),
        model_name=msg.model_name,
        insufficient_context=msg.insufficient_context,
        created_at=msg.created_at,
    )


def _to_session_summary(session: ChatSession) -> ChatSessionSummary:
    msgs = session.messages or []
    preview: str | None = None
    if msgs:
        last_text = " ".join(msgs[-1].content.split())
        preview = last_text[:120] + ("..." if len(last_text) > 120 else "")
    return ChatSessionSummary(
        id=session.id,
        title=session.title,
        message_count=len(msgs),
        last_message_preview=preview,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def _get_owned_session(
    db: Session,
    session_id: str,
    owner_id: str,
    with_messages: bool = False,
) -> ChatSession:
    stmt = select(ChatSession).where(
        ChatSession.id == session_id,
        ChatSession.owner_id == owner_id,
    )
    if with_messages:
        stmt = stmt.options(selectinload(ChatSession.messages))
    session = db.execute(stmt).scalar_one_or_none()
    if session is None:
        raise AppException(
            message=f"Chat session '{session_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="chat_session_not_found",
        )
    return session


def create_chat_session(
    db: Session,
    owner_id: str,
    title: str | None = None,
) -> ChatSessionSummary:
    """Create and persist a new chat session owned by owner_id."""
    session = ChatSession(
        owner_id=owner_id,
        title=title or DEFAULT_SESSION_TITLE,
    )
    try:
        db.add(session)
        db.commit()
        db.refresh(session)
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            message="Failed to create chat session.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc

    return ChatSessionSummary(
        id=session.id,
        title=session.title,
        message_count=0,
        last_message_preview=None,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def list_chat_sessions(
    db: Session,
    owner_id: str,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ChatSessionSummary], int]:
    """List paginated chat sessions owned by owner_id, ordered by updated_at descending."""
    total = int(
        db.execute(
            select(func.count(ChatSession.id)).where(ChatSession.owner_id == owner_id)
        ).scalar_one()
    )
    stmt = (
        select(ChatSession)
        .options(selectinload(ChatSession.messages))
        .where(ChatSession.owner_id == owner_id)
        .order_by(ChatSession.updated_at.desc(), ChatSession.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    sessions = list(db.execute(stmt).scalars().all())
    return [_to_session_summary(s) for s in sessions], total


def get_chat_session_detail(
    db: Session,
    session_id: str,
    owner_id: str,
) -> ChatSessionDetailResponse:
    """Return owned chat session metadata and ordered messages."""
    session = _get_owned_session(db, session_id, owner_id, with_messages=True)
    return ChatSessionDetailResponse(
        session=_to_session_summary(session),
        messages=[_to_message_item(m) for m in session.messages],
    )


def rename_chat_session(
    db: Session,
    session_id: str,
    owner_id: str,
    title: str,
) -> ChatSessionSummary:
    """Update the title of an owned chat session."""
    session = _get_owned_session(db, session_id, owner_id, with_messages=True)
    session.title = title
    session.updated_at = datetime.now(timezone.utc)
    try:
        db.commit()
        db.refresh(session)
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            message="Failed to rename chat session.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc
    return _to_session_summary(session)


def delete_chat_session(
    db: Session,
    session_id: str,
    owner_id: str,
) -> str:
    """Delete an owned chat session and cascade-delete all its messages."""
    session = _get_owned_session(db, session_id, owner_id, with_messages=False)
    try:
        db.delete(session)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            message="Failed to delete chat session.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc
    return session_id


def send_session_message(
    db: Session,
    session_id: str,
    owner_id: str,
    question: str,
    document_ids: list[str] | None,
    ask_all: bool,
    top_k: int | None,
    rag_service: RagService,
) -> ChatSessionMessageResponse:
    """Run grounded RAG QA inside an owned session and persist user + assistant messages."""
    session = _get_owned_session(db, session_id, owner_id, with_messages=True)

    effective_ask_all = ask_all or not document_ids
    rag_result = rag_service.answer_question(
        db=db,
        question=question,
        owner_id=owner_id,
        document_ids=None if effective_ask_all else document_ids,
        ask_all=effective_ask_all,
        top_k=top_k,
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
    citations_payload = json.dumps([c.model_dump() for c in citations_models])

    user_msg = ChatMessage(
        session_id=session.id,
        owner_id=owner_id,
        role="user",
        content=question.strip(),
        citations_json=None,
        model_name=None,
        insufficient_context=False,
    )
    assistant_msg = ChatMessage(
        session_id=session.id,
        owner_id=owner_id,
        role="assistant",
        content=rag_result.answer,
        citations_json=citations_payload,
        model_name=rag_result.model,
        insufficient_context=rag_result.insufficient_context,
    )

    if session.title == DEFAULT_SESSION_TITLE and len(session.messages) == 0:
        session.title = build_session_title_from_question(question)
    session.updated_at = datetime.now(timezone.utc)

    try:
        db.add(user_msg)
        db.add(assistant_msg)
        db.commit()
        db.refresh(session)
        db.refresh(user_msg)
        db.refresh(assistant_msg)
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            message="Failed to persist chat conversation messages.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc

    return ChatSessionMessageResponse(
        session=_to_session_summary(session),
        user_message=_to_message_item(user_msg),
        assistant_message=_to_message_item(assistant_msg),
        answer=rag_result.answer,
        citations=citations_models,
        retrieved_chunks_count=rag_result.retrieved_chunks_count,
        model=rag_result.model,
        insufficient_context=rag_result.insufficient_context,
    )
