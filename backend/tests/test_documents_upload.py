"""Integration tests for secure PDF upload, PyPDF extraction, DB persistence, and deletion."""

from collections.abc import Generator
from pathlib import Path
import tempfile

from fastapi.testclient import TestClient
from pypdf import PdfWriter
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.dependencies import get_current_owner_id
from app.database.base import Base
from app.database.connection import get_db
from app.main import create_application


def _build_sample_pdf_bytes(
    pages_text: list[str],
    title: str | None = None,
    author: str | None = None,
) -> bytes:
    """Create a real, valid PDF byte payload with Helvetica text on each page."""
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # 1: Catalog, 2: Pages (placeholders updated after page objects are built)
    catalog_id = add_obj(b"")
    pages_id = add_obj(b"")
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_ids: list[int] = []
    for text in pages_text:
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_data = (
            f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
            if text
            else b""
        )
        content_obj = (
            f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream"
        )
        content_id = add_obj(content_obj)
        page_obj = (
            f"<< /Type /Page /Parent {pages_id} 0 R "
            f"/MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        page_ids.append(add_obj(page_obj))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = (
        f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>".encode("ascii")
    )
    objects[catalog_id - 1] = (
        f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    )

    info_id: int | None = None
    if title or author:
        info_parts = []
        if title:
            info_parts.append(f"/Title ({title})")
        if author:
            info_parts.append(f"/Author ({author})")
        info_id = add_obj(f"<< {' '.join(info_parts)} >>".encode("latin-1"))

    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for idx, obj_body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{idx} 0 obj\n".encode("ascii"))
        pdf.extend(obj_body)
        pdf.extend(b"\nendobj\n")

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    trailer_info = f" /Info {info_id} 0 R" if info_id else ""
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R{trailer_info} >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(pdf)


@pytest.fixture
def doc_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, Path], None, None]:
    """Provide a TestClient backed by an isolated test DB and persistent upload folder."""
    db_file = tmp_path / "test_documents.db"
    upload_dir = tmp_path / "persistent_uploads"
    faiss_dir = tmp_path / "persistent_faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")

    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_application()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_owner_id] = lambda: "test-user-docs"

    with TestClient(app) as client:
        yield client, upload_dir

    app.dependency_overrides.clear()
    engine.dispose()


def test_upload_extract_list_detail_stream_and_delete_pdf(
    doc_client: tuple[TestClient, Path],
) -> None:
    """Valid multi-page PDF uploads, extracts per-page text, streams, and deletes cleanly."""
    client, upload_dir = doc_client
    pdf_bytes = _build_sample_pdf_bytes(
        pages_text=[
            "Machine Learning Foundations on Page One.",
            "FAISS Vector Indexing on Page Two.",
        ],
        title="ML Handbook",
        author="DocuMind Author",
    )

    upload_resp = client.post(
        "/api/v1/documents/upload",
        files={"file": ("ml_handbook.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_resp.status_code == 201
    payload = upload_resp.json()
    assert payload["success"] is True

    doc = payload["document"]
    doc_id = doc["id"]
    assert doc["original_filename"] == "ml_handbook.pdf"
    assert doc["file_size"] == len(pdf_bytes)
    assert doc["page_count"] == 2
    assert doc["processing_status"] == "processed"
    assert doc["pdf_title"] == "ML Handbook"
    assert doc["pdf_author"] == "DocuMind Author"
    assert doc["extracted_char_count"] > 0

    stored_file = upload_dir / f"{doc_id}.pdf"
    assert stored_file.is_file()
    assert str(stored_file.resolve()).startswith(str(upload_dir.resolve()))
    assert Path(tempfile.gettempdir()) not in stored_file.parents

    # List endpoint
    list_resp = client.get("/api/v1/documents")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1
    assert list_resp.json()["items"][0]["id"] == doc_id

    # Detail + preserved page numbers
    detail_resp = client.get(f"/api/v1/documents/{doc_id}")
    assert detail_resp.status_code == 200
    pages = detail_resp.json()["pages"]
    assert len(pages) == 2
    assert pages[0]["page_number"] == 1
    assert "Machine Learning Foundations" in pages[0]["content"]
    assert pages[1]["page_number"] == 2
    assert "FAISS Vector Indexing" in pages[1]["content"]

    # File stream endpoint
    file_resp = client.get(f"/api/v1/documents/{doc_id}/file")
    assert file_resp.status_code == 200
    assert file_resp.headers["content-type"] == "application/pdf"
    assert file_resp.content == pdf_bytes

    # Delete endpoint removes DB record and file on disk
    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted_id"] == doc_id
    assert not stored_file.exists()

    missing_resp = client.get(f"/api/v1/documents/{doc_id}")
    assert missing_resp.status_code == 404


def test_duplicate_filenames_do_not_overwrite(
    doc_client: tuple[TestClient, Path],
) -> None:
    """Uploading the same filename twice stores two distinct UUID documents."""
    client, upload_dir = doc_client
    pdf_a = _build_sample_pdf_bytes(["Version A content"])
    pdf_b = _build_sample_pdf_bytes(["Version B content"])

    resp_a = client.post(
        "/api/v1/documents/upload",
        files={"file": ("shared_name.pdf", pdf_a, "application/pdf")},
    )
    resp_b = client.post(
        "/api/v1/documents/upload",
        files={"file": ("shared_name.pdf", pdf_b, "application/pdf")},
    )

    assert resp_a.status_code == 201
    assert resp_b.status_code == 201
    id_a = resp_a.json()["document"]["id"]
    id_b = resp_b.json()["document"]["id"]
    assert id_a != id_b
    assert (upload_dir / f"{id_a}.pdf").is_file()
    assert (upload_dir / f"{id_b}.pdf").is_file()


def test_path_traversal_filename_is_sanitized(
    doc_client: tuple[TestClient, Path],
) -> None:
    """Unsafe path traversal filenames are stripped and never escape upload_dir."""
    client, upload_dir = doc_client
    pdf_bytes = _build_sample_pdf_bytes(["Safe body text"])

    resp = client.post(
        "/api/v1/documents/upload",
        files={"file": ("../../etc/passwd_report.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 201
    doc = resp.json()["document"]
    assert "/" not in doc["original_filename"]
    assert "\\" not in doc["original_filename"]
    assert ".." not in doc["original_filename"]
    assert (upload_dir / f"{doc['id']}.pdf").is_file()


def test_rejects_invalid_extension_mime_and_spoofed_signature(
    doc_client: tuple[TestClient, Path],
) -> None:
    """Validation rejects bad extensions, non-PDF MIME types, and spoofed .pdf bytes."""
    client, upload_dir = doc_client

    # Bad extension
    r_ext = client.post(
        "/api/v1/documents/upload",
        files={"file": ("notes.txt", b"%PDF-1.4 fake", "application/pdf")},
    )
    assert r_ext.status_code == 400
    assert r_ext.json()["error"]["code"] == "invalid_file_extension"

    # Bad MIME
    r_mime = client.post(
        "/api/v1/documents/upload",
        files={"file": ("notes.pdf", b"%PDF-1.4 fake", "text/plain")},
    )
    assert r_mime.status_code == 415
    assert r_mime.json()["error"]["code"] == "invalid_mime_type"

    # Spoofed .pdf + application/pdf without %PDF- signature
    r_sig = client.post(
        "/api/v1/documents/upload",
        files={"file": ("evil.pdf", b"MZ\x90\x00not a real pdf", "application/pdf")},
    )
    assert r_sig.status_code == 415
    assert r_sig.json()["error"]["code"] == "invalid_pdf_signature"
    assert list(upload_dir.iterdir()) == []


def test_rejects_empty_and_corrupted_and_oversized_pdfs(
    doc_client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rejects 0-byte, blank/unreadable, corrupted, and oversized PDFs without leaving files."""
    client, upload_dir = doc_client

    # 0-byte file
    r_zero = client.post(
        "/api/v1/documents/upload",
        files={"file": ("zero.pdf", b"", "application/pdf")},
    )
    assert r_zero.status_code == 400
    assert r_zero.json()["error"]["code"] == "empty_file"

    # Blank / unreadable PDF (valid PDF structure with 0 extractable text)
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    from io import BytesIO

    blank_buf = BytesIO()
    writer.write(blank_buf)
    r_blank = client.post(
        "/api/v1/documents/upload",
        files={"file": ("blank.pdf", blank_buf.getvalue(), "application/pdf")},
    )
    assert r_blank.status_code == 422
    assert r_blank.json()["error"]["code"] == "empty_or_unreadable_pdf"

    # Corrupted PDF (has %PDF- header but invalid/truncated body)
    r_corrupt = client.post(
        "/api/v1/documents/upload",
        files={"file": ("corrupt.pdf", b"%PDF-1.4\n%%corrupted-garbage-data", "application/pdf")},
    )
    assert r_corrupt.status_code == 422
    assert r_corrupt.json()["error"]["code"] == "corrupted_pdf"

    # Oversized file check
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
    big_pdf = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 128))
    r_big = client.post(
        "/api/v1/documents/upload",
        files={"file": ("huge.pdf", big_pdf, "application/pdf")},
    )
    assert r_big.status_code == 413
    assert r_big.json()["error"]["code"] == "file_too_large"
    assert list(upload_dir.iterdir()) == []
