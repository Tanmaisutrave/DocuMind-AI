"""PyPDF text and metadata extraction service with corruption and empty-PDF detection."""

from dataclasses import dataclass
from pathlib import Path

from fastapi import status
from pypdf import PdfReader
from pypdf.errors import PdfReadError, PdfStreamError

from app.core.exceptions import AppException


@dataclass(frozen=True)
class ExtractedPage:
    """Extracted text and character count for a 1-indexed PDF page."""

    page_number: int
    content: str
    char_count: int


@dataclass(frozen=True)
class ExtractedPdfResult:
    """Full extraction output for a processed PDF document."""

    page_count: int
    extracted_char_count: int
    pdf_title: str | None
    pdf_author: str | None
    pages: list[ExtractedPage]


def _clean_metadata_value(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\x00", "").strip()
    if not text:
        return None
    return text[:255]


def extract_pdf_content(pdf_path: Path) -> ExtractedPdfResult:
    """Extract per-page text and metadata from a PDF file using PyPDF."""
    try:
        reader = PdfReader(str(pdf_path), strict=False)
    except (PdfReadError, PdfStreamError, ValueError, EOFError, OSError) as exc:
        raise AppException(
            message="The uploaded file is corrupted or not a valid PDF document.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="corrupted_pdf",
            details=str(exc),
        ) from exc

    if reader.is_encrypted:
        raise AppException(
            message="Encrypted or password-protected PDF files are not supported.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="encrypted_pdf",
        )

    try:
        total_pages = len(reader.pages)
    except (PdfReadError, PdfStreamError, ValueError, KeyError, IndexError) as exc:
        raise AppException(
            message="Unable to read PDF page tree; the file may be corrupted.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="corrupted_pdf",
            details=str(exc),
        ) from exc

    if total_pages == 0:
        raise AppException(
            message="The uploaded PDF contains zero pages.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="empty_or_unreadable_pdf",
        )

    metadata = reader.metadata or {}
    pdf_title = _clean_metadata_value(metadata.get("/Title"))
    pdf_author = _clean_metadata_value(metadata.get("/Author"))

    extracted_pages: list[ExtractedPage] = []
    total_chars = 0
    total_non_whitespace = 0

    for page_index, page in enumerate(reader.pages, start=1):
        try:
            raw_text = page.extract_text() or ""
        except (PdfReadError, PdfStreamError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise AppException(
                message=f"Failed to extract text from page {page_index}; PDF stream is unreadable or corrupted.",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="corrupted_pdf",
                details=str(exc),
            ) from exc

        cleaned_text = raw_text.replace("\x00", "").strip()
        char_count = len(cleaned_text)
        total_chars += char_count
        if cleaned_text:
            total_non_whitespace += len("".join(cleaned_text.split()))

        extracted_pages.append(
            ExtractedPage(
                page_number=page_index,
                content=cleaned_text,
                char_count=char_count,
            )
        )

    if total_non_whitespace == 0:
        raise AppException(
            message=(
                "The uploaded PDF contains no extractable text "
                "(it may be empty or an OCR-less scanned image)."
            ),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="empty_or_unreadable_pdf",
        )

    return ExtractedPdfResult(
        page_count=total_pages,
        extracted_char_count=total_chars,
        pdf_title=pdf_title,
        pdf_author=pdf_author,
        pages=extracted_pages,
    )
