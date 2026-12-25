"""Pydantic schemas for PDF document upload, metadata, pages, indexing, and search."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ProcessingStatus = Literal["processing", "processed", "failed"]
EmbeddingStatus = Literal["pending", "indexed", "failed"]


class DocumentSummaryItem(BaseModel):
    """Document metadata returned in list and upload responses."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    owner_id: str = "default"
    original_filename: str
    mime_type: str
    file_size: int
    page_count: int
    extracted_char_count: int
    processing_status: str
    embedding_status: str = "pending"
    embedding_model: str | None = None
    chunk_count: int = 0
    error_message: str | None = None
    pdf_title: str | None = None
    pdf_author: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentRecord(DocumentSummaryItem):
    """Full authoritative MongoDB document metadata including stored file path."""

    stored_filename: str
    file_path: str


class DocumentPageRecord(BaseModel):
    """Authoritative MongoDB document page record."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    owner_id: str
    page_number: int
    content: str
    char_count: int


class DocumentChunkRecord(BaseModel):
    """Authoritative MongoDB document chunk record mapped 1:1 to a FAISS int64 ID."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    chunk_uid: str
    document_id: str
    owner_id: str
    faiss_id: int
    page_number: int
    chunk_index: int
    content: str
    content_hash: str
    char_count: int
    embedding_model: str
    created_at: datetime
    updated_at: datetime


class DocumentUploadResponse(BaseModel):
    """Response payload returned after uploading and processing a PDF."""

    success: bool = True
    message: str
    document: DocumentSummaryItem


class DocumentListResponse(BaseModel):
    """Paginated list of uploaded PDF documents."""

    items: list[DocumentSummaryItem]
    total: int
    limit: int
    offset: int


class DocumentPageItem(BaseModel):
    """Extracted text content for a single PDF page."""

    model_config = ConfigDict(from_attributes=True)

    page_number: int
    char_count: int
    content: str


class DocumentDetailResponse(BaseModel):
    """Detailed document metadata with extracted page previews."""

    document: DocumentSummaryItem
    pages: list[DocumentPageItem]


class DocumentDeleteResponse(BaseModel):
    """Confirmation payload after deleting a document, its file, and its FAISS vectors."""

    success: bool = True
    deleted_id: str
    removed_vectors: int = 0
    message: str


class DocumentIndexResponse(BaseModel):
    """Result payload after chunking and embedding a document into FAISS."""

    success: bool = True
    document_id: str
    embedding_status: str
    embedding_model: str
    chunk_count: int
    skipped_repeated_embedding: bool = False
    message: str


class SemanticSearchRequest(BaseModel):
    """Request payload for semantic similarity search across indexed documents."""

    query: str = Field(..., min_length=1, max_length=2000)
    document_ids: list[str] | None = None
    top_k: int = Field(default=5, ge=1, le=20)


class SemanticSearchMatch(BaseModel):
    """A single retrieved chunk passage with document and page provenance."""

    chunk_id: int
    chunk_uid: str
    document_id: str
    original_filename: str
    page_number: int
    chunk_index: int
    score: float
    content: str


class SemanticSearchResponse(BaseModel):
    """Response payload for semantic vector search."""

    query: str
    embedding_model: str
    matches: list[SemanticSearchMatch]
