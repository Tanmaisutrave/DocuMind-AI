"""Document upload, indexing, semantic search, listing, streaming, and deletion endpoints."""

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.document import (
    DocumentDeleteResponse,
    DocumentDetailResponse,
    DocumentIndexResponse,
    DocumentListResponse,
    DocumentPageItem,
    DocumentSummaryItem,
    DocumentUploadResponse,
    SemanticSearchMatch,
    SemanticSearchRequest,
    SemanticSearchResponse,
)
from app.services.document_service import (
    delete_document_by_id,
    get_document_file_path,
    get_document_with_pages,
    list_documents,
    upload_and_process_document,
)
from app.services.indexing_service import index_document, semantic_search_documents

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and process a PDF document",
)
async def upload_document(
    file: UploadFile = File(..., description="PDF document to upload and extract"),
    auto_index: bool = Query(
        default=True,
        description="Automatically chunk and index into FAISS when Gemini API key is configured.",
    ),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    """Validate, store, extract text/pages with PyPDF, and save metadata to MySQL."""
    document = await upload_and_process_document(
        db=db,
        upload_file=file,
        auto_index=auto_index,
    )
    return DocumentUploadResponse(
        success=True,
        message="PDF uploaded and processed successfully.",
        document=DocumentSummaryItem.model_validate(document),
    )


@router.post(
    "/{document_id}/index",
    response_model=DocumentIndexResponse,
    summary="Chunk and embed a document into FAISS",
)
async def index_uploaded_document(
    document_id: str,
    force_reindex: bool = Query(
        default=False,
        description="Re-generate embeddings even if matching chunks are already indexed.",
    ),
    db: Session = Depends(get_db),
) -> DocumentIndexResponse:
    """Split extracted PDF pages into chunks, generate Gemini embeddings, and update FAISS."""
    result = index_document(
        db=db,
        document_id=document_id,
        force_reindex=force_reindex,
    )
    msg = (
        "Document already indexed with current model and content; skipped repeated embedding."
        if result.skipped_repeated_embedding
        else "Document chunks embedded and indexed into FAISS successfully."
    )
    return DocumentIndexResponse(
        success=True,
        document_id=result.document_id,
        embedding_status=result.embedding_status,
        embedding_model=result.embedding_model,
        chunk_count=result.chunk_count,
        skipped_repeated_embedding=result.skipped_repeated_embedding,
        message=msg,
    )


@router.post(
    "/search",
    response_model=SemanticSearchResponse,
    summary="Semantic search across indexed PDF documents",
)
async def search_documents(
    payload: SemanticSearchRequest,
    db: Session = Depends(get_db),
) -> SemanticSearchResponse:
    """Query FAISS vector storage and return ranked passages with PDF page provenance."""
    model_name, matches = semantic_search_documents(
        db=db,
        query=payload.query,
        document_ids=payload.document_ids,
        top_k=payload.top_k,
    )
    return SemanticSearchResponse(
        query=payload.query,
        embedding_model=model_name,
        matches=[
            SemanticSearchMatch(
                chunk_id=item.chunk_id,
                chunk_uid=item.chunk_uid,
                document_id=item.document_id,
                original_filename=item.original_filename,
                page_number=item.page_number,
                chunk_index=item.chunk_index,
                score=item.score,
                content=item.content,
            )
            for item in matches
        ],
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
    """Delete document metadata, extracted pages, FAISS vectors, and the stored PDF file."""
    deleted_id, removed_vectors = delete_document_by_id(db=db, document_id=document_id)
    return DocumentDeleteResponse(
        success=True,
        deleted_id=deleted_id,
        removed_vectors=removed_vectors,
        message="Document and associated vector index entries deleted successfully.",
    )
