"""Security helpers for validating PDF uploads and preventing path traversal."""

from pathlib import Path, PurePosixPath, PureWindowsPath
import re
from uuid import UUID

from fastapi import status

from app.core.exceptions import AppException

ALLOWED_PDF_MIME_TYPES: frozenset[str] = frozenset(
    {
        "application/pdf",
        "application/x-pdf",
    }
)
PDF_MAGIC_SIGNATURE: bytes = b"%PDF-"
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*]')


def sanitize_original_filename(raw_filename: str | None) -> str:
    """Extract a safe display filename without directory traversal or control characters."""
    if not raw_filename:
        return "document.pdf"

    # Strip both POSIX and Windows directory components regardless of server OS.
    posix_name = PurePosixPath(raw_filename).name
    clean_name = PureWindowsPath(posix_name).name
    clean_name = _CONTROL_CHARS_RE.sub("", clean_name)
    clean_name = _UNSAFE_FILENAME_RE.sub("_", clean_name).strip(" .")

    if not clean_name:
        clean_name = "document.pdf"

    if len(clean_name) > 255:
        stem = clean_name[:251]
        clean_name = f"{stem}.pdf" if not stem.lower().endswith(".pdf") else stem

    return clean_name


def validate_pdf_upload_metadata(
    filename: str | None,
    content_type: str | None,
) -> str:
    """Validate uploaded filename extension and declared MIME type."""
    safe_name = sanitize_original_filename(filename)
    if not safe_name.lower().endswith(".pdf"):
        raise AppException(
            message="Invalid file extension. Only .pdf documents are allowed.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_file_extension",
        )

    normalized_mime = (content_type or "").split(";")[0].strip().lower()
    if normalized_mime not in ALLOWED_PDF_MIME_TYPES:
        raise AppException(
            message=(
                f"Invalid MIME type '{normalized_mime or 'unknown'}'. "
                "Expected application/pdf."
            ),
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="invalid_mime_type",
        )

    return safe_name


def validate_pdf_magic_bytes(leading_bytes: bytes) -> bool:
    """Verify the PDF magic header (%PDF-) near the start of the byte stream."""
    if not leading_bytes:
        return False
    # Strip optional UTF-8 BOM or leading whitespace before checking %PDF- signature.
    stripped = leading_bytes[:1024].lstrip(b"\xef\xbb\xbf\r\n\t ")
    return stripped.startswith(PDF_MAGIC_SIGNATURE)


def build_stored_filename(document_id: str) -> str:
    """Build a collision-free UUID-based PDF filename."""
    parsed = UUID(document_id)
    return f"{parsed}.pdf"


def resolve_safe_storage_path(upload_root: Path, relative_or_name: str) -> Path:
    """Resolve a path strictly inside upload_root, blocking any traversal escape."""
    resolved_root = upload_root.resolve()
    candidate = (resolved_root / relative_or_name).resolve()
    if not candidate.is_relative_to(resolved_root) or candidate == resolved_root:
        raise AppException(
            message="Invalid storage path detected.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_storage_path",
        )
    return candidate
