"""Authenticated MongoDB RAG chat and persistent chat history endpoints."""

from fastapi import APIRouter, Depends, Query, status
from pymongo.asynchronous.database import AsyncDatabase

from app.core.dependencies import get_current_owner_id
from app.database.mongo import get_mongo_database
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
from app.services.chat_history_service import (
    create_chat_session,
    delete_chat_session,
    get_chat_session_detail,
    list_chat_sessions,
    rename_chat_session,
    send_session_message,
)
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
    rag_service: RagService = Depends(get_rag_service),
) -> ChatAskResponse:
    """Retrieve passages from selected MongoDB documents and generate a grounded Gemini answer."""
    result = await rag_service.answer_question(
        mongo_db=mongo_db,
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
    rag_service: RagService = Depends(get_rag_service),
) -> ChatAskResponse:
    """Retrieve passages across all owner-accessible indexed PDFs and answer with citations."""
    result = await rag_service.answer_question(
        mongo_db=mongo_db,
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionSummary:
    """Create a MongoDB chat session owned by the authenticated user."""
    title = payload.title if payload is not None else None
    document_ids = payload.document_ids if payload is not None else None
    return await create_chat_session(
        mongo_db=mongo_db,
        owner_id=owner_id,
        title=title,
        document_ids=document_ids,
    )


@router.get(
    "/sessions",
    response_model=ChatSessionListResponse,
    summary="List the current user's chat conversations",
)
async def list_sessions_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionListResponse:
    """List authenticated user's chat sessions ordered by updated_at descending."""
    items, total = await list_chat_sessions(
        mongo_db=mongo_db,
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
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionDetailResponse:
    """Return owned session metadata and paginated chronological message history."""
    return await get_chat_session_detail(
        mongo_db=mongo_db,
        session_id=session_id,
        owner_id=owner_id,
        limit=limit,
        offset=offset,
    )


@router.patch(
    "/sessions/{session_id}",
    response_model=ChatSessionSummary,
    summary="Rename a chat conversation",
)
async def rename_session_endpoint(
    session_id: str,
    payload: ChatSessionRenameRequest,
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionSummary:
    """Update conversation title for an owned MongoDB session."""
    return await rename_chat_session(
        mongo_db=mongo_db,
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> ChatSessionDeleteResponse:
    """Delete an owned MongoDB chat session and cascade-delete its messages."""
    deleted_id = await delete_chat_session(
        mongo_db=mongo_db,
        session_id=session_id,
        owner_id=owner_id,
    )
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
    rag_service: RagService = Depends(get_rag_service),
) -> ChatSessionMessageResponse:
    """Save user question, run grounded RAG, save assistant reply & citations, and return result."""
    return await send_session_message(
        mongo_db=mongo_db,
        session_id=session_id,
        owner_id=owner_id,
        question=payload.question,
        document_ids=payload.document_ids,
        ask_all=payload.ask_all,
        top_k=payload.top_k,
        rag_service=rag_service,
    )
