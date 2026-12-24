"""Document upload, listing, detail, streaming, deletion (MongoDB) & M4-M6 AI/indexing endpoints."""

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from pymongo.asynchronous.database import AsyncDatabase
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.dependencies import get_current_owner_id
from app.database.connection import get_db, get_optional_mysql_db
from app.database.mongo import get_mongo_database, resolve_optional_mongo_database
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
from app.schemas.intelligence import (
    DocumentCompareRequest,
    DocumentCompareResponse,
    InsightsRequest,
    InsightsResponse,
    SuggestedQuestionsRequest,
    SuggestedQuestionsResponse,
    SummaryRequest,
    SummaryResponse,
)
from app.services.comparison_service import compare_documents
from app.services.document_service import (
    delete_document_by_id,
    get_document_file_path,
    get_document_with_pages,
    list_documents,
    upload_and_process_document,
)
from app.services.indexing_service import index_document, semantic_search_documents
from app.services.insights_service import extract_document_insights
from app.services.mysql_document_compat import (
    ensure_mysql_documents_for_legacy_services,
    sync_mongo_document_indexing_status,
)
from app.services.rag_service import ChatModelClient
from app.services.suggested_questions_service import generate_suggested_questions
from app.services.summary_service import summarize_document

router = APIRouter(prefix="/documents", tags=["Documents"])


def get_intelligence_chat_client() -> ChatModelClient | None:
    """Optional chat client dependency (None resolves the configured Gemini model)."""
    return None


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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    mysql_db: Session | None = Depends(get_optional_mysql_db),
    owner_id: str = Depends(get_current_owner_id),
) -> DocumentUploadResponse:
    """Validate, store, extract text/pages with PyPDF, and persist metadata to MongoDB."""
    document = await upload_and_process_document(
        mongo_db=mongo_db,
        upload_file=file,
        owner_id=owner_id,
        auto_index=auto_index,
        mysql_db=mysql_db,
    )
    return DocumentUploadResponse(
        success=True,
        message="PDF uploaded and processed successfully.",
        document=DocumentSummaryItem.model_validate(document),
    )


@router.post(
    "/compare",
    response_model=DocumentCompareResponse,
    summary="Compare two or more indexed PDF documents",
)
async def compare_uploaded_documents(
    payload: DocumentCompareRequest,
    request: Request,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    chat_client: ChatModelClient | None = Depends(get_intelligence_chat_client),
) -> DocumentCompareResponse:
    """Retrieve passages via FAISS across selected documents and synthesize a cited comparison."""
    mongo_db = await resolve_optional_mongo_database(request)
    await ensure_mysql_documents_for_legacy_services(
        mongo_db=mongo_db,
        mysql_db=db,
        document_ids=payload.document_ids,
        owner_id=owner_id,
    )
    return await run_in_threadpool(
        compare_documents,
        db=db,
        document_ids=payload.document_ids,
        comparison_question=payload.comparison_question,
        owner_id=owner_id,
        top_k_per_doc=payload.top_k_per_doc,
        chat_client=chat_client,
    )


@router.post(
    "/search",
    response_model=SemanticSearchResponse,
    summary="Semantic search across indexed PDF documents",
)
async def search_documents(
    payload: SemanticSearchRequest,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
) -> SemanticSearchResponse:
    """Query FAISS vector storage and return ranked passages with PDF page provenance."""
    model_name, matches = await run_in_threadpool(
        semantic_search_documents,
        db=db,
        query=payload.query,
        owner_id=owner_id,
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


@router.post(
    "/{document_id}/index",
    response_model=DocumentIndexResponse,
    summary="Chunk and embed a document into FAISS",
)
async def index_uploaded_document(
    document_id: str,
    request: Request,
    force_reindex: bool = Query(
        default=False,
        description="Re-generate embeddings even if matching chunks are already indexed.",
    ),
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
) -> DocumentIndexResponse:
    """Split extracted PDF pages into chunks, generate Gemini embeddings, and update FAISS."""
    mongo_db = await resolve_optional_mongo_database(request)
    await ensure_mysql_documents_for_legacy_services(
        mongo_db=mongo_db,
        mysql_db=db,
        document_ids=[document_id],
        owner_id=owner_id,
    )
    result = await run_in_threadpool(
        index_document,
        db=db,
        document_id=document_id,
        owner_id=owner_id,
        force_reindex=force_reindex,
    )
    if mongo_db is not None:
        await sync_mongo_document_indexing_status(
            mongo_db=mongo_db,
            mysql_db=db,
            document_id=document_id,
            owner_id=owner_id,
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
    "/{document_id}/summary",
    response_model=SummaryResponse,
    summary="Generate or retrieve an AI summary for a document",
)
async def create_document_summary(
    document_id: str,
    payload: SummaryRequest,
    request: Request,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    chat_client: ChatModelClient | None = Depends(get_intelligence_chat_client),
) -> SummaryResponse:
    """Generate a brief, detailed, or executive summary from stored document pages."""
    mongo_db = await resolve_optional_mongo_database(request)
    await ensure_mysql_documents_for_legacy_services(
        mongo_db=mongo_db,
        mysql_db=db,
        document_ids=[document_id],
        owner_id=owner_id,
    )
    return await run_in_threadpool(
        summarize_document,
        db=db,
        document_id=document_id,
        summary_type=payload.summary_type,
        regenerate=payload.regenerate,
        owner_id=owner_id,
        chat_client=chat_client,
    )


@router.post(
    "/{document_id}/insights",
    response_model=InsightsResponse,
    summary="Extract structured key insights and topics from a document",
)
async def create_document_insights(
    document_id: str,
    payload: InsightsRequest,
    request: Request,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    chat_client: ChatModelClient | None = Depends(get_intelligence_chat_client),
) -> InsightsResponse:
    """Extract topics, keywords, findings with page provenance, entities, and conclusions."""
    mongo_db = await resolve_optional_mongo_database(request)
    await ensure_mysql_documents_for_legacy_services(
        mongo_db=mongo_db,
        mysql_db=db,
        document_ids=[document_id],
        owner_id=owner_id,
    )
    return await run_in_threadpool(
        extract_document_insights,
        db=db,
        document_id=document_id,
        regenerate=payload.regenerate,
        owner_id=owner_id,
        chat_client=chat_client,
    )


@router.post(
    "/{document_id}/suggested-questions",
    response_model=SuggestedQuestionsResponse,
    summary="Generate or retrieve suggested questions for a document",
)
async def create_suggested_questions(
    document_id: str,
    payload: SuggestedQuestionsRequest,
    request: Request,
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_owner_id),
    chat_client: ChatModelClient | None = Depends(get_intelligence_chat_client),
) -> SuggestedQuestionsResponse:
    """Generate 5-10 categorized, non-duplicate questions answerable from the PDF."""
    mongo_db = await resolve_optional_mongo_database(request)
    await ensure_mysql_documents_for_legacy_services(
        mongo_db=mongo_db,
        mysql_db=db,
        document_ids=[document_id],
        owner_id=owner_id,
    )
    return await run_in_threadpool(
        generate_suggested_questions,
        db=db,
        document_id=document_id,
        regenerate=payload.regenerate,
        owner_id=owner_id,
        chat_client=chat_client,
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> DocumentListResponse:
    """Return uploaded documents from MongoDB ordered by newest first."""
    items, total = await list_documents(
        mongo_db=mongo_db,
        owner_id=owner_id,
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> DocumentDetailResponse:
    """Return metadata and preserved 1-indexed page text from MongoDB."""
    document, pages = await get_document_with_pages(
        mongo_db=mongo_db,
        document_id=document_id,
        owner_id=owner_id,
    )
    return DocumentDetailResponse(
        document=DocumentSummaryItem.model_validate(document),
        pages=[DocumentPageItem.model_validate(page) for page in pages],
    )


@router.get(
    "/{document_id}/file",
    summary="Stream stored PDF file",
)
async def stream_document_file(
    document_id: str,
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    owner_id: str = Depends(get_current_owner_id),
) -> FileResponse:
    """Serve the stored PDF file safely with sanitized inline filename."""
    document, file_path = await get_document_file_path(
        mongo_db=mongo_db,
        document_id=document_id,
        owner_id=owner_id,
    )
    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        filename=document.original_filename,
        content_disposition_type="inline",
    )


@router.delete(
    "/{document_id}",
    response_model=DocumentDeleteResponse,
    summary="Delete an uploaded document",
)
async def remove_document(
    document_id: str,
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    mysql_db: Session | None = Depends(get_optional_mysql_db),
    owner_id: str = Depends(get_current_owner_id),
) -> DocumentDeleteResponse:
    """Delete MongoDB document metadata, pages, legacy chunks/FAISS vectors, and stored PDF."""
    deleted_id, removed_vectors = await delete_document_by_id(
        mongo_db=mongo_db,
        document_id=document_id,
        owner_id=owner_id,
        mysql_db=mysql_db,
    )
    return DocumentDeleteResponse(
        success=True,
        deleted_id=deleted_id,
        removed_vectors=removed_vectors,
        message="Document and associated vector index entries deleted successfully.",
    )
