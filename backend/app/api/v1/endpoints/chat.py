"""Grounded RAG chat question-answering endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.chat import (
    ChatAskAllRequest,
    ChatAskRequest,
    ChatAskResponse,
    CitationItem,
)
from app.services.rag_service import RagAnswerResult, RagService

router = APIRouter(prefix="/chat", tags=["RAG Chat"])


def get_current_owner_id() -> str:
    """Resolve owner identity strictly on the server (never from client input)."""
    return "default"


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
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    rag_service: RagService = Depends(get_rag_service),
) -> ChatAskResponse:
    """Retrieve passages from selected documents and generate a grounded Gemini answer."""
    result = rag_service.answer_question(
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
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    rag_service: RagService = Depends(get_rag_service),
) -> ChatAskResponse:
    """Retrieve passages across all owner-accessible indexed PDFs and answer with citations."""
    result = rag_service.answer_question(
        db=db,
        question=payload.question,
        owner_id=owner_id,
        document_ids=None,
        ask_all=True,
        top_k=payload.top_k,
    )
    return _to_chat_response(result)
