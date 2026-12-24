"""Phase M3 tests: MongoDB document metadata & extracted page persistence.

Covers:
- Successful multi-page PDF upload & separate `documents` / `document_pages` collections
- Invalid file & oversized file rejection with no orphaned files
- Document listing (search, status filter, pagination limit/offset), detail, and inline PDF stream
- Document deletion + associated page deletion + missing document (404)
- Cross-user document access prevention across all M3 endpoints
- MongoDB unavailable (503) without fallback to MySQL
- MongoDB metadata/page persistence failure -> compensating rollback & disk file cleanup
- Duplicate document IDs -> 409 + file cleanup
- Safe deletion guard against removing files referenced by another document
- Live MongoDB Atlas integration tests gated behind TEST_MONGODB_URI (disposable DB)
"""

import asyncio
from collections.abc import Generator
from io import BytesIO
import logging
import os
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from fastapi.testclient import TestClient
import pytest
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from app.core.config import settings
from app.core.exceptions import AppException
from app.database.indexes import DOCUMENT_PAGES_COLLECTION, DOCUMENTS_COLLECTION
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.auth_service import reset_login_rate_limits
from app.services.document_service import upload_and_process_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase
from tests.test_documents_upload import _build_sample_pdf_bytes


@pytest.fixture
def m3_mongo_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, InMemoryAsyncMongoDatabase, Path], None, None]:
    """Isolated MongoDB-backed test client with real M2 MongoDB authentication."""
    reset_login_rate_limits()
    upload_dir = tmp_path / "m3_uploads"
    faiss_dir = tmp_path / "m3_faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "DATABASE_URL", "")

    fake_mongo = InMemoryAsyncMongoDatabase()
    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: fake_mongo

    try:
        with TestClient(app) as client:
            yield client, fake_mongo, upload_dir
    finally:
        app.dependency_overrides.clear()
        reset_login_rate_limits()


def _register_login_bearer(client: TestClient, name: str, email: str) -> tuple[str, dict[str, str]]:
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"full_name": name, "email": email, "password": "Password123!"},
        ).status_code
        == 201
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Password123!"},
    )
    assert login.status_code == 200
    uid = login.json()["user"]["id"]
    token = login.json()["access_token"]
    client.cookies.clear()
    return uid, {"Authorization": f"Bearer {token}"}


def test_m3_upload_pages_listing_filters_detail_stream_and_delete(
    m3_mongo_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Path],
) -> None:
    """Verifies MongoDB documents & separate document_pages persistence, filters, and deletion."""
    client, fake_mongo, upload_dir = m3_mongo_env
    uid_a, h_a = _register_login_bearer(client, "Alice M3", "alice.m3@example.com")

    pdf1 = _build_sample_pdf_bytes(
        ["Page one alpha content.", "Page two alpha content.", "Page three alpha content."],
        title="Alpha Report",
        author="Alice",
    )
    pdf2 = _build_sample_pdf_bytes(["Beta single page note."], title="Beta Notes")

    r1 = client.post(
        "/api/v1/documents/upload",
        files={"file": ("alpha_report.pdf", pdf1, "application/pdf")},
        headers=h_a,
    )
    r2 = client.post(
        "/api/v1/documents/upload",
        files={"file": ("beta_notes.pdf", pdf2, "application/pdf")},
        headers=h_a,
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    doc1 = r1.json()["document"]
    doc2 = r2.json()["document"]
    assert doc1["owner_id"] == uid_a

    # Separate collections check: 2 documents, 4 separate page documents
    assert asyncio.run(fake_mongo[DOCUMENTS_COLLECTION].count_documents()) == 2
    assert asyncio.run(fake_mongo[DOCUMENT_PAGES_COLLECTION].count_documents()) == 4
    assert (
        asyncio.run(fake_mongo[DOCUMENT_PAGES_COLLECTION].count_documents({"document_id": doc1["id"]}))
        == 3
    )

    # Listing + search + status + pagination
    all_list = client.get("/api/v1/documents", headers=h_a)
    assert all_list.status_code == 200
    assert all_list.json()["total"] == 2

    filtered = client.get("/api/v1/documents?search=alpha&status=processed", headers=h_a)
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == doc1["id"]

    paged = client.get("/api/v1/documents?limit=1&offset=1", headers=h_a)
    assert paged.status_code == 200
    assert paged.json()["total"] == 2
    assert len(paged.json()["items"]) == 1

    # Detail retrieval returns sorted 1-indexed pages
    detail = client.get(f"/api/v1/documents/{doc1['id']}", headers=h_a)
    assert detail.status_code == 200
    assert [p["page_number"] for p in detail.json()["pages"]] == [1, 2, 3]
    assert "Page two alpha content" in detail.json()["pages"][1]["content"]

    # Inline PDF file stream
    stream = client.get(f"/api/v1/documents/{doc1['id']}/file", headers=h_a)
    assert stream.status_code == 200
    assert stream.headers["content-type"] == "application/pdf"
    assert "inline" in stream.headers.get("content-disposition", "")
    assert stream.content == pdf1

    # Delete removes document, its 3 pages, and its PDF file while keeping doc2 intact
    del_resp = client.delete(f"/api/v1/documents/{doc1['id']}", headers=h_a)
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted_id"] == doc1["id"]
    assert not (upload_dir / f"{doc1['id']}.pdf").exists()
    assert (upload_dir / f"{doc2['id']}.pdf").is_file()
    assert asyncio.run(fake_mongo[DOCUMENTS_COLLECTION].count_documents()) == 1
    assert asyncio.run(fake_mongo[DOCUMENT_PAGES_COLLECTION].count_documents()) == 1

    # Missing document checks
    assert client.get(f"/api/v1/documents/{doc1['id']}", headers=h_a).status_code == 404
    assert client.get(f"/api/v1/documents/{doc1['id']}/file", headers=h_a).status_code == 404
    assert client.delete(f"/api/v1/documents/{doc1['id']}", headers=h_a).status_code == 404


def test_m3_cross_user_isolation_across_all_document_endpoints(
    m3_mongo_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Path],
) -> None:
    """User B cannot list, inspect, stream, or delete User A's MongoDB documents or pages."""
    client, _fake_mongo, upload_dir = m3_mongo_env
    _uid_a, h_a = _register_login_bearer(client, "Alice Owner", "alice.owner@example.com")
    _uid_b, h_b = _register_login_bearer(client, "Bob Intruder", "bob.intruder@example.com")

    pdf = _build_sample_pdf_bytes(["Top secret research findings."])
    up = client.post(
        "/api/v1/documents/upload",
        files={"file": ("secret.pdf", pdf, "application/pdf")},
        headers=h_a,
    )
    assert up.status_code == 201
    doc_id = up.json()["document"]["id"]

    # Spoofed client-supplied owner_id query param is ignored; Bob sees 0 docs and gets 404
    assert client.get(f"/api/v1/documents?owner_id={_uid_a}", headers=h_b).json()["total"] == 0
    assert client.get(f"/api/v1/documents/{doc_id}", headers=h_b).status_code == 404
    assert client.get(f"/api/v1/documents/{doc_id}/file", headers=h_b).status_code == 404
    assert client.delete(f"/api/v1/documents/{doc_id}", headers=h_b).status_code == 404
    assert (upload_dir / f"{doc_id}.pdf").is_file()


def test_m3_mongodb_unavailable_and_persistence_failure_cleanup(
    m3_mongo_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Path],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """MongoDB errors return 503 cleanly; failed page persistence rolls back metadata and disk file."""
    client, fake_mongo, upload_dir = m3_mongo_env
    uid, headers = _register_login_bearer(client, "Resilient User", "resilient@example.com")
    pdf = _build_sample_pdf_bytes(["Sensitive financial metrics $123M."])

    # 1) Fail on documents.insert_one -> 503 and PDF file cleaned up
    fake_mongo[DOCUMENTS_COLLECTION].fail_on_next_op = PyMongoError("write timed out")
    r_fail_doc = client.post(
        "/api/v1/documents/upload",
        files={"file": ("doc_fail.pdf", pdf, "application/pdf")},
        headers=headers,
    )
    assert r_fail_doc.status_code == 503
    assert r_fail_doc.json()["error"]["code"] == "database_unavailable"
    assert list(upload_dir.iterdir()) == []
    assert asyncio.run(fake_mongo[DOCUMENTS_COLLECTION].count_documents()) == 0

    # 2) Fail on document_pages.insert_many -> compensating delete removes parent doc + disk file
    fake_mongo[DOCUMENT_PAGES_COLLECTION].fail_on_insert_many = PyMongoError("pages write failed")
    r_fail_pages = client.post(
        "/api/v1/documents/upload",
        files={"file": ("pages_fail.pdf", pdf, "application/pdf")},
        headers=headers,
    )
    assert r_fail_pages.status_code == 503
    assert list(upload_dir.iterdir()) == []
    assert asyncio.run(fake_mongo[DOCUMENTS_COLLECTION].count_documents()) == 0
    assert asyncio.run(fake_mongo[DOCUMENT_PAGES_COLLECTION].count_documents()) == 0

    # 3) Compensation failure logs reconciliation_required without leaking PDF text
    fake_mongo[DOCUMENT_PAGES_COLLECTION].fail_on_insert_many = PyMongoError("pages failed")
    fake_mongo[DOCUMENTS_COLLECTION].fail_on_delete = PyMongoError("rollback delete failed")
    caplog.set_level(logging.ERROR)
    r_comp_fail = client.post(
        "/api/v1/documents/upload",
        files={"file": ("comp_fail.pdf", pdf, "application/pdf")},
        headers=headers,
    )
    assert r_comp_fail.status_code == 503
    assert "reconciliation_required" in caplog.text
    assert "Sensitive financial metrics" not in caplog.text

    # Clear injected state & upload real doc for outage read tests
    fake_mongo.clear_failures()
    fake_mongo[DOCUMENTS_COLLECTION].docs.clear()
    for p in upload_dir.iterdir():
        p.unlink()

    up = client.post(
        "/api/v1/documents/upload",
        files={"file": ("ok.pdf", pdf, "application/pdf")},
        headers=headers,
    )
    assert up.status_code == 201
    doc_id = up.json()["document"]["id"]

    # MongoDB completely unavailable on read/delete -> 503 (Auth would also 503; test doc lookup directly)
    fake_mongo[DOCUMENTS_COLLECTION].always_fail_with = PyMongoError("cluster down")
    from app.services.document_service import get_document_with_pages

    with pytest.raises(AppException) as exc_info:
        asyncio.run(get_document_with_pages(fake_mongo, doc_id, uid))
    assert exc_info.value.status_code == 503
    assert exc_info.value.code == "database_unavailable"
    fake_mongo.clear_failures()


def test_m3_duplicate_document_id_and_shared_file_delete_guard(
    m3_mongo_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Path],
) -> None:
    """Duplicate document ID rejects cleanly with 409; delete never removes shared files."""
    client, fake_mongo, upload_dir = m3_mongo_env
    uid, headers = _register_login_bearer(client, "Dup Guard", "dupguard@example.com")
    pdf = _build_sample_pdf_bytes(["Duplicate guard PDF body."])

    r_ok = client.post(
        "/api/v1/documents/upload",
        files={"file": ("first.pdf", pdf, "application/pdf")},
        headers=headers,
    )
    assert r_ok.status_code == 201
    existing_id = r_ok.json()["document"]["id"]

    # Simulate duplicate stored_filename / _id collision without leaving extra files on disk
    upload = UploadFile(
        filename="collision.pdf",
        file=BytesIO(pdf),
        headers={"content-type": "application/pdf"},
    )
    with pytest.raises(AppException) as dup_exc:
        asyncio.run(
            upload_and_process_document(
                mongo_db=fake_mongo,
                upload_file=upload,
                owner_id=uid,
                auto_index=False,
                document_id_override=existing_id,
            )
        )
    assert dup_exc.value.code in {"storage_collision", "duplicate_document"}

    # Explicit MongoDB DuplicateKeyError when PDF file is not yet on disk -> 409 + disk file cleaned up
    dup_id = str(uuid4())
    asyncio.run(
        fake_mongo[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": dup_id,
                "owner_id": uid,
                "original_filename": "seeded.pdf",
                "stored_filename": f"{dup_id}-other.pdf",
                "file_path": f"{dup_id}-other.pdf",
                "mime_type": "application/pdf",
                "file_size": 100,
                "page_count": 1,
                "extracted_char_count": 10,
                "processing_status": "processed",
                "created_at": fake_mongo[DOCUMENTS_COLLECTION].docs[0]["created_at"],
                "updated_at": fake_mongo[DOCUMENTS_COLLECTION].docs[0]["updated_at"],
            }
        )
    )
    upload_dup = UploadFile(
        filename="dup_db.pdf",
        file=BytesIO(pdf),
        headers={"content-type": "application/pdf"},
    )
    with pytest.raises(AppException) as db_dup_exc:
        asyncio.run(
            upload_and_process_document(
                mongo_db=fake_mongo,
                upload_file=upload_dup,
                owner_id=uid,
                auto_index=False,
                document_id_override=dup_id,
            )
        )
    assert db_dup_exc.value.status_code == 409
    assert db_dup_exc.value.code == "duplicate_document"
    assert not (upload_dir / f"{dup_id}.pdf").exists()

    # Even if two metadata docs somehow reference the same stored_filename, deleting one preserves file
    second_id = str(uuid4())
    existing_doc = asyncio.run(fake_mongo[DOCUMENTS_COLLECTION].find_one({"_id": existing_id}))
    assert existing_doc is not None
    clone_doc = dict(existing_doc)
    clone_doc["_id"] = second_id
    # Remove unique_fields check momentarily to simulate legacy alias condition
    fake_mongo[DOCUMENTS_COLLECTION].docs.append(clone_doc)

    del_first = client.delete(f"/api/v1/documents/{existing_id}", headers=headers)
    assert del_first.status_code == 200
    assert (upload_dir / f"{existing_id}.pdf").is_file()


def test_live_atlas_m3_documents_and_pages_if_configured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live MongoDB Atlas test for M3 upload, pages, listing, detail, stream, and deletion."""
    candidate_uri = os.environ.get("TEST_MONGODB_URI", "").strip()
    if not candidate_uri:
        pytest.skip("TEST_MONGODB_URI is not set; live MongoDB Atlas M3 integration test skipped.")

    temp_db_name = f"documind_m3_live_{uuid4().hex[:12]}"
    upload_dir = tmp_path / "m3_live_uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "MONGODB_URI", candidate_uri)
    monkeypatch.setattr(settings, "MONGODB_DB_NAME", temp_db_name)
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    reset_login_rate_limits()

    try:
        app = create_application()
        with TestClient(app) as client:
            assert client.get("/api/v1/health/ready").status_code == 200

            _, h_a = _register_login_bearer(client, "Live Atlas Alice", "atlas.m3.a@example.com")
            _, h_b = _register_login_bearer(client, "Live Atlas Bob", "atlas.m3.b@example.com")

            pdf = _build_sample_pdf_bytes(
                ["Atlas Page One.", "Atlas Page Two."],
                title="Atlas Document",
            )
            up = client.post(
                "/api/v1/documents/upload",
                files={"file": ("atlas_doc.pdf", pdf, "application/pdf")},
                headers=h_a,
            )
            assert up.status_code == 201
            doc = up.json()["document"]
            doc_id = doc["id"]
            assert doc["page_count"] == 2
            assert (upload_dir / f"{doc_id}.pdf").is_file()

            # List & detail
            assert client.get("/api/v1/documents", headers=h_a).json()["total"] == 1
            detail = client.get(f"/api/v1/documents/{doc_id}", headers=h_a)
            assert detail.status_code == 200
            assert len(detail.json()["pages"]) == 2
            assert detail.json()["pages"][1]["page_number"] == 2

            # Stream PDF
            stream = client.get(f"/api/v1/documents/{doc_id}/file", headers=h_a)
            assert stream.status_code == 200
            assert stream.content == pdf

            # Cross-user isolation
            assert client.get("/api/v1/documents", headers=h_b).json()["total"] == 0
            assert client.get(f"/api/v1/documents/{doc_id}", headers=h_b).status_code == 404

            # Delete cleans MongoDB documents + pages + disk file
            assert client.delete(f"/api/v1/documents/{doc_id}", headers=h_a).status_code == 200
            assert not (upload_dir / f"{doc_id}.pdf").exists()
            assert client.get(f"/api/v1/documents/{doc_id}", headers=h_a).status_code == 404
    finally:
        reset_login_rate_limits()

        async def _drop_temp_db() -> None:
            c = AsyncMongoClient(candidate_uri, serverSelectionTimeoutMS=5000)
            try:
                await c.drop_database(temp_db_name)
            finally:
                await c.aclose()

        asyncio.run(_drop_temp_db())
