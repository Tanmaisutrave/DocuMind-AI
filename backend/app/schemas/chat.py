"""Pydantic schemas for grounded RAG Q&A and persistent chat history."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


def _validate_non_empty_question(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Question must not be empty or whitespace only.")
    return cleaned


def _clean_document_ids(value: list[str]) -> list[str]:
    cleaned: list[str] = []
    for item in value:
        doc_id = item.strip()
        if not doc_id:
            raise ValueError("document_ids must not contain empty strings.")
        if doc_id not in cleaned:
            cleaned.append(doc_id)
    if not cleaned:
        raise ValueError("At least one valid document_id is required.")
    return cleaned


class ChatAskRequest(BaseModel):
    """Request payload for asking a question against selected documents."""

    question: str = Field(..., min_length=1, max_length=2000)
    document_ids: list[str] = Field(..., min_length=1, max_length=50)
    top_k: int | None = Field(default=None, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def check_question(cls, value: str) -> str:
        """Ensure question contains non-whitespace content."""
        return _validate_non_empty_question(value)

    @field_validator("document_ids")
    @classmethod
    def check_document_ids(cls, value: list[str]) -> list[str]:
        """Deduplicate document IDs and reject blank values."""
        return _clean_document_ids(value)


class ChatAskAllRequest(BaseModel):
    """Request payload for asking a question across all indexed owner documents."""

    question: str = Field(..., min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def check_question(cls, value: str) -> str:
        """Ensure question contains non-whitespace content."""
        return _validate_non_empty_question(value)


class CitationItem(BaseModel):
    """Source citation mapped directly to a retrieved document chunk and PDF page."""

    document_id: str
    original_filename: str
    page_number: int
    chunk_id: int
    relevant_excerpt: str


class ChatAskResponse(BaseModel):
    """Grounded RAG answer payload with source citations."""

    answer: str
    citations: list[CitationItem]
    retrieved_chunks_count: int
    model: str
    insufficient_context: bool


class ChatSessionCreateRequest(BaseModel):
    """Request payload to create a persistent chat session."""

    title: str | None = Field(default=None, max_length=200)
    document_ids: list[str] | None = Field(default=None, max_length=50)

    @field_validator("title")
    @classmethod
    def check_title(cls, value: str | None) -> str | None:
        """Normalize optional title."""
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None

    @field_validator("document_ids")
    @classmethod
    def check_document_ids(cls, value: list[str] | None) -> list[str] | None:
        """Validate optional document scope when provided."""
        if value is None:
            return None
        return _clean_document_ids(value)


class ChatSessionRenameRequest(BaseModel):
    """Request payload to rename a chat session."""

    title: str = Field(..., min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def check_title(cls, value: str) -> str:
        """Ensure title is non-empty after whitespace normalization."""
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Conversation title must not be empty.")
        return cleaned


class ChatSessionSummary(BaseModel):
    """Metadata summary for a user's persistent chat session."""

    id: str
    title: str
    document_ids: list[str] = Field(default_factory=list)
    message_count: int = 0
    last_message_preview: str | None = None
    created_at: datetime
    updated_at: datetime
    last_activity_at: datetime | None = None


class ChatSessionListResponse(BaseModel):
    """List of persistent chat sessions ordered by most recently updated."""

    items: list[ChatSessionSummary]
    total: int


class ChatMessageItem(BaseModel):
    """Persisted user or assistant chat message."""

    id: str | int
    session_id: str
    role: Literal["user", "assistant"]
    content: str
    citations: list[CitationItem] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    model_name: str | None = None
    insufficient_context: bool = False
    created_at: datetime


class ChatSessionDetailResponse(BaseModel):
    """Full conversation metadata and paginated ordered message history."""

    session: ChatSessionSummary
    messages: list[ChatMessageItem]
    total_messages: int = 0
    limit: int = 100
    offset: int = 0


class ChatSessionDeleteResponse(BaseModel):
    """Confirmation payload after deleting a conversation."""

    success: bool = True
    deleted_id: str
    message: str


class ChatSessionMessageRequest(BaseModel):
    """Request payload to ask a RAG question inside a persistent chat session."""

    question: str = Field(..., min_length=1, max_length=2000)
    document_ids: list[str] | None = Field(default=None, max_length=50)
    ask_all: bool = False
    top_k: int | None = Field(default=None, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def check_question(cls, value: str) -> str:
        """Ensure question is non-empty."""
        return _validate_non_empty_question(value)

    @field_validator("document_ids")
    @classmethod
    def check_document_ids(cls, value: list[str] | None) -> list[str] | None:
        """Validate optional document_ids when provided."""
        if value is None:
            return None
        return _clean_document_ids(value)


class ChatSessionMessageResponse(BaseModel):
    """Response returned after persisting user question and grounded assistant answer."""

    session: ChatSessionSummary
    user_message: ChatMessageItem
    assistant_message: ChatMessageItem
    answer: str
    citations: list[CitationItem]
    retrieved_chunks_count: int
    model: str
    insufficient_context: bool
