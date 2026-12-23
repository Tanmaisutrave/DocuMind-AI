"""Text chunking service preserving document ID, ownership, and PDF page numbers."""

from dataclasses import dataclass
import hashlib
from typing import Sequence
from uuid import uuid4

from fastapi import status
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.config import settings
from app.core.exceptions import AppException


@dataclass(frozen=True)
class ChunkInputPage:
    """Extracted page input for chunking."""

    page_number: int
    content: str


@dataclass(frozen=True)
class TextChunkData:
    """A single chunk with preserved document, owner, and page provenance."""

    chunk_uid: str
    document_id: str
    owner_id: str
    page_number: int
    chunk_index: int
    content: str
    content_hash: str
    char_count: int


def compute_content_hash(text: str) -> str:
    """Return a deterministic SHA-256 digest for normalized chunk content."""
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def split_pages_into_chunks(
    document_id: str,
    owner_id: str,
    pages: Sequence[ChunkInputPage],
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[TextChunkData]:
    """Split extracted PDF pages into overlapping chunks while preserving page numbers."""
    effective_size = chunk_size if chunk_size is not None else settings.CHUNK_SIZE
    effective_overlap = (
        chunk_overlap if chunk_overlap is not None else settings.CHUNK_OVERLAP
    )

    if effective_size < 50:
        raise AppException(
            message="chunk_size must be at least 50 characters.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_chunk_config",
        )
    if effective_overlap < 0 or effective_overlap >= effective_size:
        raise AppException(
            message="chunk_overlap must be >= 0 and strictly less than chunk_size.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_chunk_config",
        )

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=effective_size,
        chunk_overlap=effective_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        length_function=len,
    )

    chunks: list[TextChunkData] = []
    running_index = 0

    for page in sorted(pages, key=lambda p: p.page_number):
        page_text = (page.content or "").strip()
        if not page_text:
            continue

        split_texts = splitter.split_text(page_text)
        for piece in split_texts:
            cleaned_piece = piece.strip()
            if not cleaned_piece:
                continue

            chunks.append(
                TextChunkData(
                    chunk_uid=str(uuid4()),
                    document_id=document_id,
                    owner_id=owner_id,
                    page_number=page.page_number,
                    chunk_index=running_index,
                    content=cleaned_piece,
                    content_hash=compute_content_hash(cleaned_piece),
                    char_count=len(cleaned_piece),
                )
            )
            running_index += 1

    if not chunks:
        raise AppException(
            message="No non-empty text chunks could be produced from this document.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="empty_chunks",
        )

    return chunks
