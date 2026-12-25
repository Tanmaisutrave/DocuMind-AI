"""Tests for text chunking, Gemini embedding orchestration, MongoDB chunks, FAISS persistence, and cleanup."""

import asyncio
from collections.abc import Generator
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.exceptions import AppException
from app.database.indexes import (
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from app.services.chunk_service import list_chunks_by_document, list_chunks_by_owner
from app.services.chunking_service import ChunkInputPage, split_pages_into_chunks
from app.services.document_service import delete_document_by_id
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document, semantic_search_documents
from app.services.vector_service import load_owner_index
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


class DeterministicTestEmbedder:
    """Deterministic keyword-projection embedding double (avoids external API calls in unit tests)."""

    KEYWORDS = (
        "machine",
        "learning",
        "faiss",
        "vector",
        "database",
        "mysql",
        "gemini",
        "security",
    )

    def __init__(self, fail_times: int = 0, always_rate_limit: bool = False) -> None:
        self.doc_calls: list[list[str]] = []
        self.query_calls: list[str] = []
        self.fail_times = fail_times
        self.always_rate_limit = always_rate_limit

    def _vectorize(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [float(lowered.count(kw)) for kw in self.KEYWORDS]
        vec.append(0.1)
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.always_rate_limit:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: rate limit exceeded")
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("429 rate limit temporary")
        self.doc_calls.append(list(texts))
        return [self._vectorize(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        self.query_calls.append(text)
        return self._vectorize(text)


@pytest.fixture
def isolated_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[InMemoryAsyncMongoDatabase, Path, Path], None, None]:
    """Provide an isolated MongoDB double plus persistent upload and FAISS directories."""
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "DATABASE_URL", "")

    fake_mongo = InMemoryAsyncMongoDatabase()
    yield fake_mongo, upload_dir, faiss_dir


def _create_extracted_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    upload_dir: Path,
    doc_id: str,
    filename: str,
    pages: list[tuple[int, str]],
    owner_id: str = "default",
) -> str:
    stored_name = f"{doc_id}.pdf"
    (upload_dir / stored_name).write_bytes(b"%PDF-1.4\n%test-placeholder")
    now = datetime.now(timezone.utc)

    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": filename,
                "stored_filename": stored_name,
                "file_path": stored_name,
                "mime_type": "application/pdf",
                "file_size": 128,
                "page_count": len(pages),
                "extracted_char_count": sum(len(t) for _, t in pages),
                "processing_status": "processed",
                "embedding_status": "pending",
                "embedding_model": None,
                "chunk_count": 0,
                "error_message": None,
                "pdf_title": None,
                "pdf_author": None,
                "created_at": now,
                "updated_at": now,
            }
        )
    )
    asyncio.run(
        mongo_db[DOCUMENT_PAGES_COLLECTION].insert_many(
            [
                {
                    "_id": str(uuid4()),
                    "document_id": doc_id,
                    "owner_id": owner_id,
                    "page_number": pnum,
                    "content": text,
                    "char_count": len(text),
                }
                for pnum, text in pages
            ]
        )
    )
    return doc_id


def test_chunking_preserves_metadata_and_overlap() -> None:
    """Chunking preserves document_id, owner_id, page_number, chunk_index, and overlap."""
    long_page_one = " ".join(f"Sentence{i} about machine learning." for i in range(40))
    long_page_two = "FAISS vector search retrieves relevant passages quickly."

    chunks = split_pages_into_chunks(
        document_id="doc-123",
        owner_id="user-abc",
        pages=[
            ChunkInputPage(page_number=2, content=long_page_two),
            ChunkInputPage(page_number=1, content=long_page_one),
        ],
        chunk_size=180,
        chunk_overlap=40,
    )

    assert len(chunks) > 2
    assert all(c.document_id == "doc-123" for c in chunks)
    assert all(c.owner_id == "user-abc" for c in chunks)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert chunks[0].page_number == 1
    assert chunks[-1].page_number == 2
    assert len({c.chunk_uid for c in chunks}) == len(chunks)

    with pytest.raises(AppException):
        split_pages_into_chunks(
            document_id="doc-123",
            owner_id="user-abc",
            pages=[ChunkInputPage(page_number=1, content="Valid text")],
            chunk_size=100,
            chunk_overlap=100,
        )


def test_embedding_service_batches_deduplicates_and_retries_rate_limits() -> None:
    """EmbeddingService batches unique chunks, avoids duplicate calls, and handles 429 retries."""
    flaky_client = DeterministicTestEmbedder(fail_times=2)
    service = EmbeddingService(
        model_name="gemini-embedding-001",
        batch_size=2,
        document_client=flaky_client,
        query_client=flaky_client,
    )

    texts = [
        "Machine learning notes.",
        "Machine learning notes.",
        "FAISS vector indexing.",
        "MySQL schema design.",
    ]
    vectors = service.embed_texts(texts)
    assert len(vectors) == 4
    assert vectors[0] == vectors[1]
    assert len(flaky_client.doc_calls) == 2

    exhausted_client = DeterministicTestEmbedder(always_rate_limit=True)
    failing_service = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=exhausted_client,
        query_client=exhausted_client,
    )
    with pytest.raises(AppException) as exc_info:
        failing_service.embed_texts(["Trigger rate limit"])
    assert exc_info.value.status_code == 429
    assert exc_info.value.code == "embedding_rate_limited"


def test_faiss_persistence_multi_pdf_retrieval_and_no_pickle(
    isolated_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Indexes persist without pickle, support multiple PDFs, and retrieve accurate pages."""
    mongo_db, upload_dir, faiss_dir = isolated_env
    fake_client = DeterministicTestEmbedder()
    embed_service = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=fake_client,
        query_client=fake_client,
    )

    doc1_id = _create_extracted_doc(
        mongo_db,
        upload_dir,
        doc_id="11111111-1111-1111-1111-111111111111",
        filename="ml_notes.pdf",
        pages=[
            (1, "Machine learning algorithms learn patterns from training data."),
            (2, "MySQL stores relational document metadata reliably."),
        ],
    )
    doc2_id = _create_extracted_doc(
        mongo_db,
        upload_dir,
        doc_id="22222222-2222-2222-2222-222222222222",
        filename="vector_guide.pdf",
        pages=[
            (1, "FAISS vector search enables fast similarity lookup across vectors."),
        ],
    )

    res1 = asyncio.run(
        index_document(mongo_db, doc1_id, owner_id="default", chunk_size=300, chunk_overlap=50, embedding_service=embed_service)
    )
    res2 = asyncio.run(
        index_document(mongo_db, doc2_id, owner_id="default", chunk_size=300, chunk_overlap=50, embedding_service=embed_service)
    )

    assert res1.embedding_status == "indexed"
    assert res1.chunk_count == 2
    assert res2.embedding_status == "indexed"
    assert res2.chunk_count == 1

    all_files = list(faiss_dir.rglob("*"))
    assert not any(p.suffix in {".pkl", ".pickle"} for p in all_files)
    assert (faiss_dir / "default" / "index.faiss").is_file()
    assert (faiss_dir / "default" / "index_meta.json").is_file()

    loaded_index, loaded_meta = load_owner_index("default")
    assert loaded_index is not None
    assert loaded_index.ntotal == 3
    assert loaded_meta is not None
    assert loaded_meta.embedding_model == "gemini-embedding-001"

    _, hits = asyncio.run(
        semantic_search_documents(
            mongo_db,
            query="FAISS vector similarity",
            owner_id="default",
            top_k=3,
            embedding_service=embed_service,
        )
    )
    assert len(hits) == 3
    assert hits[0].document_id == doc2_id
    assert hits[0].original_filename == "vector_guide.pdf"
    assert hits[0].page_number == 1

    _, scoped_hits = asyncio.run(
        semantic_search_documents(
            mongo_db,
            query="MySQL relational metadata",
            owner_id="default",
            document_ids=[doc1_id],
            top_k=3,
            embedding_service=embed_service,
        )
    )
    assert len(scoped_hits) == 2
    assert all(hit.document_id == doc1_id for hit in scoped_hits)
    assert scoped_hits[0].page_number == 2


def test_avoids_repeated_embeddings_and_isolates_users(
    isolated_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Skips redundant Gemini calls on re-index/identical chunks and isolates user vectors."""
    mongo_db, upload_dir, faiss_dir = isolated_env
    fake_client = DeterministicTestEmbedder()
    embed_service = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=fake_client,
        query_client=fake_client,
    )

    shared_text = "Security and JWT isolation protect multi-user documents."
    doc_a1 = _create_extracted_doc(
        mongo_db,
        upload_dir,
        doc_id="33333333-3333-3333-3333-333333333333",
        filename="alpha_1.pdf",
        pages=[(1, shared_text)],
        owner_id="user_alpha",
    )
    doc_a2 = _create_extracted_doc(
        mongo_db,
        upload_dir,
        doc_id="44444444-4444-4444-4444-444444444444",
        filename="alpha_2.pdf",
        pages=[(1, shared_text)],
        owner_id="user_alpha",
    )
    doc_b1 = _create_extracted_doc(
        mongo_db,
        upload_dir,
        doc_id="55555555-5555-5555-5555-555555555555",
        filename="beta_secret.pdf",
        pages=[(1, "Gemini secret vector belonging only to user beta.")],
        owner_id="user_beta",
    )

    asyncio.run(index_document(mongo_db, doc_a1, owner_id="user_alpha", embedding_service=embed_service))
    calls_after_first = len(fake_client.doc_calls)

    repeat_res = asyncio.run(
        index_document(mongo_db, doc_a1, owner_id="user_alpha", embedding_service=embed_service)
    )
    assert repeat_res.skipped_repeated_embedding is True
    assert len(fake_client.doc_calls) == calls_after_first

    reuse_res = asyncio.run(
        index_document(mongo_db, doc_a2, owner_id="user_alpha", embedding_service=embed_service)
    )
    assert reuse_res.chunk_count == 1
    assert len(fake_client.doc_calls) == calls_after_first

    asyncio.run(index_document(mongo_db, doc_b1, owner_id="user_beta", embedding_service=embed_service))
    assert (faiss_dir / "user_alpha" / "index.faiss").is_file()
    assert (faiss_dir / "user_beta" / "index.faiss").is_file()

    _, alpha_hits = asyncio.run(
        semantic_search_documents(
            mongo_db,
            query="Gemini secret vector",
            owner_id="user_alpha",
            top_k=5,
            embedding_service=embed_service,
        )
    )
    assert all(h.document_id != doc_b1 for h in alpha_hits)


def test_delete_document_cleans_mysql_and_faiss_vectors(
    isolated_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Deleting a document removes both MongoDB chunks and associated FAISS vectors."""
    mongo_db, upload_dir, _faiss_dir = isolated_env
    fake_client = DeterministicTestEmbedder()
    embed_service = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=fake_client,
        query_client=fake_client,
    )

    doc1_id = _create_extracted_doc(
        mongo_db,
        upload_dir,
        doc_id="66666666-6666-6666-6666-666666666666",
        filename="delete_me.pdf",
        pages=[
            (1, "Machine learning chapter one."),
            (2, "Machine learning chapter two."),
        ],
    )
    doc2_id = _create_extracted_doc(
        mongo_db,
        upload_dir,
        doc_id="77777777-7777-7777-7777-777777777777",
        filename="keep_me.pdf",
        pages=[(1, "MySQL database administration guide.")],
    )

    asyncio.run(index_document(mongo_db, doc1_id, owner_id="default", embedding_service=embed_service))
    asyncio.run(index_document(mongo_db, doc2_id, owner_id="default", embedding_service=embed_service))

    loaded_before, _ = load_owner_index("default")
    assert loaded_before is not None and loaded_before.ntotal == 3

    deleted_id, removed_vectors = asyncio.run(delete_document_by_id(mongo_db, doc1_id, owner_id="default"))
    assert deleted_id == doc1_id
    assert removed_vectors == 2

    loaded_after, _ = load_owner_index("default")
    assert loaded_after is not None and loaded_after.ntotal == 1

    remaining_chunks = asyncio.run(list_chunks_by_owner(mongo_db, "default"))
    assert len(remaining_chunks) == 1
    assert remaining_chunks[0].document_id == doc2_id
    assert asyncio.run(list_chunks_by_document(mongo_db, doc1_id, "default")) == []

    _, hits = asyncio.run(
        semantic_search_documents(
            mongo_db,
            query="Machine learning",
            owner_id="default",
            top_k=5,
            embedding_service=embed_service,
        )
    )
    assert len(hits) == 1
    assert hits[0].document_id == doc2_id


def test_index_and_search_http_endpoints(
    isolated_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HTTP /index and /search endpoints index MongoDB documents and return page-cited matches."""
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_owner_id
    from app.database.mongo import get_mongo_database
    from app.main import create_application

    mongo_db, upload_dir, _faiss_dir = isolated_env
    fake_client = DeterministicTestEmbedder()

    monkeypatch.setattr(
        "app.services.indexing_service.EmbeddingService",
        lambda *args, **kwargs: EmbeddingService(
            model_name="gemini-embedding-001",
            document_client=fake_client,
            query_client=fake_client,
        ),
    )

    doc_id = _create_extracted_doc(
        mongo_db,
        upload_dir,
        doc_id="88888888-8888-8888-8888-888888888888",
        filename="http_test.pdf",
        pages=[
            (1, "Introductory overview of relational tables."),
            (2, "Gemini embeddings power FAISS semantic search."),
        ],
    )

    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: mongo_db
    app.dependency_overrides[get_current_owner_id] = lambda: "default"

    with TestClient(app) as client:
        idx_resp = client.post(f"/api/v1/documents/{doc_id}/index")
        assert idx_resp.status_code == 200
        idx_data = idx_resp.json()
        assert idx_data["embedding_status"] == "indexed"
        assert idx_data["chunk_count"] == 2
        assert asyncio.run(mongo_db[DOCUMENT_CHUNKS_COLLECTION].count_documents()) == 2

        search_resp = client.post(
            "/api/v1/documents/search",
            json={"query": "Gemini FAISS semantic search", "top_k": 2},
        )
        assert search_resp.status_code == 200
        search_data = search_resp.json()
        assert search_data["embedding_model"] == "gemini-embedding-001"
        assert search_data["matches"][0]["document_id"] == doc_id
        assert search_data["matches"][0]["page_number"] == 2

    app.dependency_overrides.clear()
