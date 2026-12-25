"""Authenticated RAG chat and persistent chat history endpoints."""

from fastapi import APIRouter, Depends, Query, Request, status
from pymongo.asynchronous.database import AsyncDatabase
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.dependencies import get_current_owner_id
from app.database.connection import get_db
from app.database.mongo import get_mongo_database, resolve_optional_mongo_database
from app.schemas.chat import (
    ChatAskAllRequest,
    ChatAskRequest,
    ChatAskResponse,
    ChatSessionCreateRequest,
    ChatSessionDeleteResponse,
    ChatSessionDetailResponse,
    ChatSessionListResponse,
    ChatSessionMessageRequest,
    ChatSessionMessageResponse,
    ChatSessionRenameRequest,
    ChatSessionSummary,
    CitationItem,
)
from app.services.auth_service import ensure_mysql_mirror_for_user
from app.services.chat_history_service import (
    create_chat_session,
    delete_chat_session,
    get_chat_session_detail,
    list_chat_sessions,
    rename_chat_session,
    send_session_message,
)
from app.services.mysql_document_compat import ensure_mysql_documents_for_legacy_services
from app.services.rag_service import RagAnswerResult, RagService

router = APIRouter(prefix="/chat", tags=["RAG Chat"])


def get_rag_service() -> RagService:
    """Provide a configured RagService instance."""
    return RagService()


def _to_chat_response(result: RagAnswerResult) -> ChatAskResponse:
    return ChatAskResponse(
        answer=result.answer,
        citations=[
            CitationItem(
                document_id=cit.document_id,
                original_filename=cit.original_filename,
                page_number=cit.page_number,
                chunk_id=cit.chunk_id,
                relevant_excerpt=cit.relevant_excerpt,
            )
            for cit in result.citations
        ],
        retrieved_chunks_count=result.retrieved_chunks_count,
        model=result.model,
        insufficient_context=result.insufficient_context,
    )


@router.post(
    "/ask",
    response_model=ChatAskResponse,
    summary="Ask a grounded question across selected PDF documents",
)
async def ask_selected_documents(
    payload: ChatAskRequest,
    request: Request,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    rag_service: RagService = Depends(get_rag_service),
) -> ChatAskResponse:
    """Retrieve passages from selected documents and generate a grounded Gemini answer."""
    mongo_db = await resolve_optional_mongo_database(request)
    await ensure_mysql_documents_for_legacy_services(
        mongo_db=mongo_db,
        mysql_db=db,
        document_ids=payload.document_ids,
        owner_id=owner_id,
    )
    result = await run_in_threadpool(
        rag_service.answer_question,
        db=db,
        question=payload.question,
        owner_id=owner_id,
        document_ids=payload.document_ids,
        ask_all=False,
        top_k=payload.top_k,
    )
    return _to_chat_response(result)


@router.post(
    "/ask-all",
    response_model=ChatAskResponse,
    summary="Ask a grounded question across all indexed documents",
)
async def ask_all_documents(
    payload: ChatAskAllRequest,
    request: Request,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    rag_service: RagService = Depends(get_rag_service),
) -> ChatAskResponse:
    """Retrieve passages across all owner-accessible indexed PDFs and answer with citations."""
    mongo_db = await resolve_optional_mongo_database(request)
    await ensure_mysql_documents_for_legacy_services(
        mongo_db=mongo_db,
        mysql_db=db,
        document_ids=None,
        owner_id=owner_id,
        sync_all_indexed=True,
    )
    result = await run_in_threadpool(
        rag_service.answer_question,
        db=db,
        question=payload.question,
        owner_id=owner_id,
        document_ids=None,
        ask_all=True,
        top_k=payload.top_k,
    )
    return _to_chat_response(result)


@router.post(
    "/sessions",
    response_model=ChatSessionSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new persistent chat conversation",
)
async def create_session_endpoint(
    payload: ChatSessionCreateRequest | None = None,
    db: Session = Depends(get_db),
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionSummary:
    """Ensure MySQL user mirror exists (M2-M4 compatibility), then create a chat session."""
    await ensure_mysql_mirror_for_user(mongo_db=mongo_db, mysql_db=db, user_id=owner_id)
    title = payload.title if payload is not None else None
    return await run_in_threadpool(create_chat_session, db=db, owner_id=owner_id, title=title)


@router.get(
    "/sessions",
    response_model=ChatSessionListResponse,
    summary="List the current user's chat conversations",
)
async def list_sessions_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionListResponse:
    """List authenticated user's chat sessions ordered by updated_at descending."""
    items, total = list_chat_sessions(
        db=db,
        owner_id=owner_id,
        limit=limit,
        offset=offset,
    )
    return ChatSessionListResponse(items=items, total=total)


@router.get(
    "/sessions/{session_id}",
    response_model=ChatSessionDetailResponse,
    summary="Get a chat conversation and its messages",
)
async def get_session_endpoint(
    session_id: str,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionDetailResponse:
    """Return owned session metadata and ordered message history."""
    return get_chat_session_detail(db=db, session_id=session_id, owner_id=owner_id)


@router.patch(
    "/sessions/{session_id}",
    response_model=ChatSessionSummary,
    summary="Rename a chat conversation",
)
async def rename_session_endpoint(
    session_id: str,
    payload: ChatSessionRenameRequest,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionSummary:
    """Update conversation title for an owned session."""
    return rename_chat_session(
        db=db,
        session_id=session_id,
        owner_id=owner_id,
        title=payload.title,
    )


@router.delete(
    "/sessions/{session_id}",
    response_model=ChatSessionDeleteResponse,
    summary="Delete a chat conversation and its messages",
)
async def delete_session_endpoint(
    session_id: str,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionDeleteResponse:
    """Delete an owned chat session and cascade-delete all messages."""
    deleted_id = delete_chat_session(db=db, session_id=session_id, owner_id=owner_id)
    return ChatSessionDeleteResponse(
        success=True,
        deleted_id=deleted_id,
        message="Conversation deleted successfully.",
    )


@router.post(
    "/sessions/{session_id}/messages",
    response_model=ChatSessionMessageResponse,
    summary="Send a RAG question inside a persistent conversation",
)
async def send_session_message_endpoint(
    session_id: str,
    payload: ChatSessionMessageRequest,
    request: Request,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    rag_service: RagService = Depends(get_rag_service),
) -> ChatSessionMessageResponse:
    """Save user question, run grounded RAG, save assistant reply & citations, and return result."""
    mongo_db = await resolve_optional_mongo_database(request)
    effective_ask_all = payload.ask_all or not payload.document_ids
    await ensure_mysql_documents_for_legacy_services(
        mongo_db=mongo_db,
        mysql_db=db,
        document_ids=None if effective_ask_all else payload.document_ids,
        owner_id=owner_id,
        sync_all_indexed=effective_ask_all,
    )
    return await run_in_threadpool(
        send_session_message,
        db=db,
        session_id=session_id,
        owner_id=owner_id,
        question=payload.question,
        document_ids=payload.document_ids,
        ask_all=payload.ask_all,
        top_k=payload.top_k,
        rag_service=rag_service,
    )
