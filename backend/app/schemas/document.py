"""Pydantic schemas for PDF document upload, metadata, pages, and deletion."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


ProcessingStatus = Literal["processing", "processed", "failed"]


class DocumentSummaryItem(BaseModel):
    """Document metadata returned in list and upload responses."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    original_filename: str
    mime_type: str
    file_size: int
    page_count: int
    extracted_char_count: int
    processing_status: str
    error_message: str | None = None
    pdf_title: str | None = None
    pdf_author: str | None = None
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
    """Confirmation payload after deleting a document and its stored PDF."""

    success: bool = True
    deleted_id: str
    message: str
