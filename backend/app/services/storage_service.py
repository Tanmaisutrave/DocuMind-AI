"""Persistent local storage service for uploaded PDF files."""

from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile, status

from app.core.config import settings
from app.core.exceptions import AppException
from app.utils.file_security import (
    build_stored_filename,
    resolve_safe_storage_path,
    validate_pdf_magic_bytes,
)

CHUNK_SIZE_BYTES = 64 * 1024


@dataclass(frozen=True)
class StoredFileInfo:
    """Metadata describing a safely persisted PDF file on disk."""

    stored_filename: str
    relative_path: str
    absolute_path: Path
    file_size: int


def ensure_upload_directory() -> Path:
    """Create the persistent upload directory if it does not exist."""
    upload_root = settings.upload_root_path
    upload_root.mkdir(parents=True, exist_ok=True)
    return upload_root


async def save_upload_file_safely(
    upload_file: UploadFile,
    document_id: str,
) -> StoredFileInfo:
    """Stream an uploaded PDF to persistent storage while enforcing magic bytes and size limits."""
    upload_root = ensure_upload_directory()
    stored_filename = build_stored_filename(document_id)
    target_path = resolve_safe_storage_path(upload_root, stored_filename)

    if target_path.exists():
        raise AppException(
            message="Document storage collision detected; existing files cannot be overwritten.",
            status_code=status.HTTP_409_CONFLICT,
            code="storage_collision",
        )

    max_bytes = settings.max_upload_size_bytes
    total_bytes = 0
    header_checked = False

    try:
        with target_path.open("xb") as out_file:
            while True:
                chunk = await upload_file.read(CHUNK_SIZE_BYTES)
                if not chunk:
                    break

                if not header_checked:
                    header_checked = True
                    if not validate_pdf_magic_bytes(chunk):
                        raise AppException(
                            message=(
                                "File content is not a valid PDF (missing %PDF- signature). "
                                "File extension alone is not trusted."
                            ),
                            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            code="invalid_pdf_signature",
                        )

                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise AppException(
                        message=(
                            f"File exceeds the maximum allowed size of "
                            f"{settings.MAX_UPLOAD_SIZE_MB} MB."
                        ),
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        code="file_too_large",
                    )

                out_file.write(chunk)

        if total_bytes == 0:
            raise AppException(
                message="Uploaded PDF file is empty (0 bytes).",
                status_code=status.HTTP_400_BAD_REQUEST,
                code="empty_file",
            )

        return StoredFileInfo(
            stored_filename=stored_filename,
            relative_path=stored_filename,
            absolute_path=target_path,
            file_size=total_bytes,
        )
    except Exception:
        remove_file_if_exists(target_path)
        raise


def remove_file_if_exists(path: Path) -> None:
    """Safely remove a file inside upload_root if present."""
    try:
        resolved_root = settings.upload_root_path.resolve()
        resolved_path = path.resolve()
        if resolved_path.is_relative_to(resolved_root) and resolved_path.is_file():
            resolved_path.unlink()
    except OSError:
        pass


def resolve_stored_document_path(relative_path: str) -> Path:
    """Resolve and verify an existing stored PDF path."""
    upload_root = ensure_upload_directory()
    target = resolve_safe_storage_path(upload_root, relative_path)
    if not target.is_file():
        raise AppException(
            message="Stored PDF file could not be found on disk.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="stored_file_missing",
        )
    return target
