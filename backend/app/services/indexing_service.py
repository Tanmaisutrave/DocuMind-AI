"""Document indexing and semantic retrieval orchestration (MySQL + Gemini + FAISS)."""

from dataclasses import dataclass

from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.exceptions import AppException
from app.models.document import Document, DocumentChunk
from app.services.chunking_service import ChunkInputPage, split_pages_into_chunks
from app.services.embedding_service import EmbeddingService
from app.services.vector_service import (
    add_vectors_to_index,
    reconstruct_vectors_by_ids,
    remove_vectors_from_index,
    search_owner_index,
)


@dataclass(frozen=True)
class IndexingResult:
    """Summary returned after indexing a document into FAISS."""

    document_id: str
    embedding_status: str
    embedding_model: str
    chunk_count: int
    skipped_repeated_embedding: bool


@dataclass(frozen=True)
class SearchResultItem:
    """Hydrated semantic search match with document and page provenance."""

    chunk_id: int
    chunk_uid: str
    document_id: str
    original_filename: str
    page_number: int
    chunk_index: int
    score: float
    content: str


def _lookup_reusable_vectors(
    db: Session,
    owner_id: str,
    embedding_model: str,
    content_hashes: set[str],
    exclude_document_id: str,
) -> dict[str, list[float]]:
    """Reuse vectors already stored in the owner's FAISS index for identical chunk hashes."""
    if not content_hashes:
        return {}

    stmt = (
        select(DocumentChunk.id, DocumentChunk.content_hash)
        .where(
            DocumentChunk.owner_id == owner_id,
            DocumentChunk.embedding_model == embedding_model,
            DocumentChunk.document_id != exclude_document_id,
            DocumentChunk.content_hash.in_(content_hashes),
        )
    )
    rows = db.execute(stmt).all()
    if not rows:
        return {}

    id_to_hash: dict[int, str] = {}
    for chunk_id, digest in rows:
        if digest not in id_to_hash.values():
            id_to_hash[int(chunk_id)] = str(digest)

    reconstructed = reconstruct_vectors_by_ids(owner_id, list(id_to_hash.keys()))
    reusable: dict[str, list[float]] = {}
    for cid, vector in reconstructed.items():
        digest = id_to_hash.get(cid)
        if digest:
            reusable[digest] = vector
    return reusable


def index_document(
    db: Session,
    document_id: str,
    owner_id: str = "default",
    force_reindex: bool = False,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    embedding_service: EmbeddingService | None = None,
) -> IndexingResult:
    """Chunk extracted PDF pages, embed via Gemini, and persist to MySQL & FAISS."""
    stmt = (
        select(Document)
        .options(selectinload(Document.pages), selectinload(Document.chunks))
        .where(Document.id == document_id, Document.owner_id == owner_id)
    )
    document = db.execute(stmt).scalar_one_or_none()
    if document is None:
        raise AppException(
            message=f"Document '{document_id}' was not found for this owner.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="document_not_found",
        )

    if not document.pages:
        raise AppException(
            message="Document has no extracted pages available to index.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="no_extracted_pages",
        )

    embedder = embedding_service or EmbeddingService()
    active_model = embedder.model_name

    chunk_inputs = [
        ChunkInputPage(page_number=page.page_number, content=page.content)
        for page in document.pages
    ]
    planned_chunks = split_pages_into_chunks(
        document_id=document.id,
        owner_id=document.owner_id,
        pages=chunk_inputs,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )

    # Skip unnecessary repeated embedding requests if document is already indexed with same model & hashes
    if (
        not force_reindex
        and document.embedding_status == "indexed"
        and document.embedding_model == active_model
        and len(document.chunks) == len(planned_chunks)
    ):
        existing_hashes = [c.content_hash for c in sorted(document.chunks, key=lambda x: x.chunk_index)]
        planned_hashes = [c.content_hash for c in planned_chunks]
        if existing_hashes == planned_hashes:
            return IndexingResult(
                document_id=document.id,
                embedding_status="indexed",
                embedding_model=active_model,
                chunk_count=len(document.chunks),
                skipped_repeated_embedding=True,
            )

    old_chunk_ids = [chunk.id for chunk in document.chunks]
    reusable_cache = _lookup_reusable_vectors(
        db=db,
        owner_id=document.owner_id,
        embedding_model=active_model,
        content_hashes={c.content_hash for c in planned_chunks},
        exclude_document_id=document.id,
    )

    new_chunk_ids: list[int] = []
    faiss_updated = False
    try:
        vectors = embedder.embed_texts(
            [c.content for c in planned_chunks],
            cached_vectors_by_hash=reusable_cache,
        )

        # Replace chunk rows in MySQL inside transaction to obtain integer IDs for FAISS IndexIDMap2
        if old_chunk_ids:
            for existing_chunk in list(document.chunks):
                db.delete(existing_chunk)
            db.flush()

        new_chunk_rows = [
            DocumentChunk(
                chunk_uid=chunk.chunk_uid,
                document_id=document.id,
                owner_id=document.owner_id,
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                content_hash=chunk.content_hash,
                char_count=chunk.char_count,
                embedding_model=active_model,
            )
            for chunk in planned_chunks
        ]
        db.add_all(new_chunk_rows)
        db.flush()

        new_chunk_ids = [row.id for row in new_chunk_rows]

        # Keep FAISS synchronized: remove stale IDs (if re-indexing) and add new IDs
        if old_chunk_ids:
            remove_vectors_from_index(document.owner_id, old_chunk_ids)
        add_vectors_to_index(
            owner_id=document.owner_id,
            embedding_model=active_model,
            chunk_ids=new_chunk_ids,
            embeddings=vectors,
        )
        faiss_updated = True

        document.embedding_status = "indexed"
        document.embedding_model = active_model
        document.chunk_count = len(new_chunk_rows)
        document.error_message = None

        db.commit()
        db.refresh(document)

        return IndexingResult(
            document_id=document.id,
            embedding_status="indexed",
            embedding_model=active_model,
            chunk_count=len(new_chunk_rows),
            skipped_repeated_embedding=False,
        )
    except AppException as exc:
        db.rollback()
        if faiss_updated and new_chunk_ids:
            remove_vectors_from_index(document.owner_id, new_chunk_ids)
        _record_indexing_failure(db, document.id, str(exc.message))
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        if faiss_updated and new_chunk_ids:
            remove_vectors_from_index(document.owner_id, new_chunk_ids)
        raise AppException(
            message="Failed to persist chunk metadata during indexing.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc


def _record_indexing_failure(db: Session, document_id: str, error_message: str) -> None:
    try:
        doc = db.execute(select(Document).where(Document.id == document_id)).scalar_one_or_none()
        if doc is not None:
            doc.embedding_status = "failed"
            doc.error_message = error_message[:1000]
            db.commit()
    except SQLAlchemyError:
        db.rollback()


def semantic_search_documents(
    db: Session,
    query: str,
    owner_id: str = "default",
    document_ids: list[str] | None = None,
    top_k: int = 5,
    embedding_service: EmbeddingService | None = None,
) -> tuple[str, list[SearchResultItem]]:
    """Search an owner's FAISS index and return hydrated document chunks with page numbers."""
    embedder = embedding_service or EmbeddingService()
    active_model = embedder.model_name

    allowed_chunk_ids: set[int] | None = None
    if document_ids is not None:
        if len(document_ids) == 0:
            return active_model, []
        chunk_id_stmt = select(DocumentChunk.id).where(
            DocumentChunk.owner_id == owner_id,
            DocumentChunk.document_id.in_(document_ids),
        )
        allowed_chunk_ids = {int(row[0]) for row in db.execute(chunk_id_stmt).all()}
        if not allowed_chunk_ids:
            return active_model, []

    query_vector = embedder.embed_query(query)
    hits = search_owner_index(
        owner_id=owner_id,
        query_embedding=query_vector,
        top_k=top_k,
        allowed_chunk_ids=allowed_chunk_ids,
        expected_embedding_model=active_model,
    )
    if not hits:
        return active_model, []

    hit_ids = [h.chunk_id for h in hits]
    rows = db.execute(
        select(DocumentChunk, Document.original_filename)
        .join(Document, DocumentChunk.document_id == Document.id)
        .where(
            DocumentChunk.owner_id == owner_id,
            DocumentChunk.id.in_(hit_ids),
        )
    ).all()

    by_id: dict[int, tuple[DocumentChunk, str]] = {
        int(chunk.id): (chunk, str(filename)) for chunk, filename in rows
    }

    results: list[SearchResultItem] = []
    for hit in hits:
        entry = by_id.get(hit.chunk_id)
        if entry is None:
            continue
        chunk, filename = entry
        results.append(
            SearchResultItem(
                chunk_id=chunk.id,
                chunk_uid=chunk.chunk_uid,
                document_id=chunk.document_id,
                original_filename=filename,
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                score=hit.score,
                content=chunk.content,
            )
        )

    return active_model, results
