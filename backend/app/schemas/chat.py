"""Pydantic schemas for grounded RAG question-answering requests and responses."""

from pydantic import BaseModel, Field, field_validator


def _validate_non_empty_question(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Question must not be empty or whitespace only.")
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
