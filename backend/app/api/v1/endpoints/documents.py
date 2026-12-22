"""Document upload, listing, inspection, file streaming, and deletion endpoints."""

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.document import (
    DocumentDeleteResponse,
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentPageItem,
    DocumentSummaryItem,
    DocumentUploadResponse,
)
from app.services.document_service import (
    delete_document_by_id,
    get_document_file_path,
    get_document_with_pages,
    list_documents,
    upload_and_process_document,
)

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and process a PDF document",
)
async def upload_document(
    file: UploadFile = File(..., description="PDF document to upload and extract"),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    """Validate, store, extract text/pages with PyPDF, and save metadata to MySQL."""
    document = await upload_and_process_document(db=db, upload_file=file)
    return DocumentUploadResponse(
        success=True,
        message="PDF uploaded and processed successfully.",
        document=DocumentSummaryItem.model_validate(document),
    )


@router.get(
    "",
    response_model=DocumentListResponse,
    summary="List uploaded documents",
)
async def get_documents(
    search: str | None = Query(default=None, description="Filter by original filename"),
    processing_status: str | None = Query(
        default=None,
        alias="status",
        description="Filter by processing status",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    """Return uploaded documents ordered by newest first."""
    items, total = list_documents(
        db=db,
        search=search,
        status_filter=processing_status,
        limit=limit,
        offset=offset,
    )
    return DocumentListResponse(
        items=[DocumentSummaryItem.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{document_id}",
    response_model=DocumentDetailResponse,
    summary="Get document metadata and extracted pages",
)
async def get_document_detail(
    document_id: str,
    db: Session = Depends(get_db),
) -> DocumentDetailResponse:
    """Return metadata and preserved 1-indexed page text for a document."""
    document = get_document_with_pages(db=db, document_id=document_id)
    return DocumentDetailResponse(
        document=DocumentSummaryItem.model_validate(document),
        pages=[DocumentPageItem.model_validate(page) for page in document.pages],
    )


@router.get(
    "/{document_id}/file",
    summary="Stream stored PDF file",
)
async def stream_document_file(
    document_id: str,
    db: Session = Depends(get_db),
) -> FileResponse:
    """Serve the stored PDF file safely with sanitized download filename."""
    document, file_path = get_document_file_path(db=db, document_id=document_id)
    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        filename=document.original_filename,
    )


@router.delete(
    "/{document_id}",
    response_model=DocumentDeleteResponse,
    summary="Delete an uploaded document",
)
async def remove_document(
    document_id: str,
    db: Session = Depends(get_db),
) -> DocumentDeleteResponse:
    """Delete document metadata, extracted pages, and the stored PDF file."""
    deleted_id = delete_document_by_id(db=db, document_id=document_id)
    return DocumentDeleteResponse(
        success=True,
        deleted_id=deleted_id,
        message="Document deleted successfully.",
    )
