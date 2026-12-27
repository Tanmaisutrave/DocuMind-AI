"""Gated live Gemini integration tests (P1.3C).

Strictly skipped unless RUN_LIVE_GEMINI_TESTS=1 is explicitly set in the process environment.
Uses temporary directories for PDFs/FAISS and an isolated disposable MongoDB database,
never modifying production `documind_ai` data or user records.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import math
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from pymongo import AsyncMongoClient

from app.core.config import _is_placeholder_value, settings
from app.database.indexes import (
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENTS_COLLECTION,
    ensure_indexes,
)
from app.services.comparison_service import compare_documents
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document, semantic_search_documents
from app.services.insights_service import extract_document_insights
from app.services.rag_service import RagService
from app.services.suggested_questions_service import generate_suggested_questions
from app.services.summary_service import summarize_document

_live_gemini_only = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_GEMINI_TESTS", "").strip() != "1",
    reason="RUN_LIVE_GEMINI_TESTS != 1; live Gemini integration tests skipped.",
)


def _generate_disposable_db_name() -> str:
    """Return a unique disposable database name distinct from protected app databases."""
    protected = {"documind_ai", settings.MONGODB_DB_NAME.strip()}
    db_name = f"documind_live_gemini_{uuid4().hex[:16]}"
    if not db_name or db_name in protected:
        raise AssertionError("Disposable database name collided with a protected database.")
    return db_name


def _require_live_gemini_and_mongo_uri() -> str:
    if not settings.is_gemini_configured:
        pytest.fail("GEMINI_API_KEY must be configured with a valid non-placeholder key.")
    uri = os.environ.get("TEST_MONGODB_URI", "").strip()
    if not uri:
        pytest.fail(
            "TEST_MONGODB_URI is required: a dedicated test MongoDB connection is mandatory "
            "for live Gemini integration tests (MONGODB_URI fallback is disabled)."
        )
    if (uri.startswith('"') and uri.endswith('"')) or (uri.startswith("'") and uri.endswith("'")):
        pytest.fail(
            "TEST_MONGODB_URI must not include surrounding quotes; re-set the raw URI."
        )
    if _is_placeholder_value(uri):
        pytest.fail(
            "TEST_MONGODB_URI contains an unfilled placeholder (such as <db_password>); "
            "replace it with the actual rotated password."
        )
    if not uri.startswith(("mongodb://", "mongodb+srv://")):
        pytest.fail(
            "TEST_MONGODB_URI must use a valid mongodb:// or mongodb+srv:// connection scheme."
        )
    parsed = urlsplit(uri)
    if not parsed.hostname:
        pytest.fail("TEST_MONGODB_URI must include a valid MongoDB hostname.")
    if any(ch.isspace() for ch in uri):
        pytest.fail("TEST_MONGODB_URI must not contain spaces or newlines.")
    authority = parsed.netloc
    if authority.count("@") > 1:
        pytest.fail(
            "TEST_MONGODB_URI has multiple '@' characters; URL-encode '@' in the password."
        )
    return uri


@asynccontextmanager
async def _disposable_mongo_db(uri: str):
    db_name = _generate_disposable_db_name()
    assert db_name != settings.MONGODB_DB_NAME
    assert db_name != "documind_ai"

    client = AsyncMongoClient(
        uri,
        tz_aware=True,
        connectTimeoutMS=settings.MONGODB_CONNECT_TIMEOUT_MS,
        serverSelectionTimeoutMS=settings.MONGODB_SERVER_SELECTION_TIMEOUT_MS,
    )
    try:
        db = client[db_name]
        await ensure_indexes(db)
        yield db
    finally:
        try:
            await client.drop_database(db_name)
        finally:
            await client.aclose()


async def _seed_live_pdf_doc(
    mongo_db,
    upload_dir: Path,
    owner_id: str,
    doc_id: str,
    filename: str,
    pages: list[tuple[int, str]],
) -> None:
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%live-gemini-test")
    now = datetime.now(timezone.utc)
    await mongo_db[DOCUMENTS_COLLECTION].insert_one(
        {
            "_id": doc_id,
            "owner_id": owner_id,
            "original_filename": filename,
            "stored_filename": stored,
            "file_path": stored,
            "mime_type": "application/pdf",
            "file_size": 256,
            "page_count": len(pages),
            "extracted_char_count": sum(len(t) for _, t in pages),
            "processing_status": "processed",
            "embedding_status": "pending",
            "embedding_model": None,
            "chunk_count": 0,
            "error_message": None,
            "created_at": now,
            "updated_at": now,
        }
    )
    await mongo_db[DOCUMENT_PAGES_COLLECTION].insert_many(
        [
            {
                "_id": str(uuid4()),
                "document_id": doc_id,
                "owner_id": owner_id,
                "page_number": pnum,
                "content": text,
                "char_count": len(text),
                "created_at": now,
            }
            for pnum, text in pages
        ]
    )


def _configure_temp_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    upload_dir = tmp_path / "live_gemini_uploads"
    faiss_dir = tmp_path / "live_gemini_faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    return upload_dir, faiss_dir


@_live_gemini_only
def test_live_gemini_embeddings_indexing_search_and_rag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tests live Gemini embeddings, FAISS normalization, search, RAG QA, and insufficient context."""
    uri = _require_live_gemini_and_mongo_uri()
    upload_dir, _faiss_dir = _configure_temp_storage(tmp_path, monkeypatch)

    async def _run() -> None:
        async with _disposable_mongo_db(uri) as db:
            # 1. Separate RETRIEVAL_DOCUMENT and RETRIEVAL_QUERY live embedding vectors
            embedder = EmbeddingService(model_name=settings.GEMINI_EMBEDDING_MODEL)
            doc_vecs = embedder.embed_texts(
                ["Solar panel efficiency reached 24.5 percent in 2026 field testing."]
            )
            query_vec = embedder.embed_query("What solar panel efficiency was recorded?")
            assert len(doc_vecs) == 1
            assert len(doc_vecs[0]) > 100
            assert len(doc_vecs[0]) == len(query_vec)

            # 2. Seed and index multi-page PDF into FAISS + disposable MongoDB
            owner_id = f"live-gemini-owner-{uuid4().hex[:8]}"
            doc_id = str(uuid4())
            await _seed_live_pdf_doc(
                db,
                upload_dir,
                owner_id=owner_id,
                doc_id=doc_id,
                filename="energy_study.pdf",
                pages=[
                    (1, "Overview of renewable grid integration challenges in northern regions."),
                    (2, "Solar panel efficiency reached 24.5 percent during 2026 field testing at Helios Lab."),
                ],
            )
            idx_res = await index_document(db, doc_id, owner_id=owner_id)
            assert idx_res.embedding_status == "indexed"
            assert idx_res.chunk_count >= 2

            # Verify stored FAISS vector is unit-normalized
            from app.services.indexing_service import list_raw_chunks_by_document
            from app.services.vector_service import reconstruct_vectors_by_ids

            chunks = await list_raw_chunks_by_document(db, doc_id, owner_id)
            reconstructed = reconstruct_vectors_by_ids(owner_id, [int(chunks[0]["faiss_id"])])
            vec_norm = math.sqrt(sum(v * v for v in reconstructed[int(chunks[0]["faiss_id"])]))
            assert abs(vec_norm - 1.0) < 1e-3

            # 3. Semantic retrieval hits page 2 cleanly
            emb_model, hits = await semantic_search_documents(
                mongo_db=db,
                query="What efficiency did solar panels reach at Helios Lab?",
                owner_id=owner_id,
                document_ids=[doc_id],
                top_k=2,
            )
            assert emb_model == settings.GEMINI_EMBEDDING_MODEL
            assert hits and hits[0].page_number == 2

            # 4. Grounded RAG Q&A with verified citations (gemini-3.6-flash)
            rag = RagService(chat_model_name=settings.GEMINI_CHAT_MODEL)
            ans = await rag.answer_question(
                mongo_db=db,
                question="What solar panel efficiency percentage was recorded at Helios Lab?",
                owner_id=owner_id,
                document_ids=[doc_id],
            )
            assert ans.insufficient_context is False
            assert ans.model == settings.GEMINI_CHAT_MODEL
            assert "24.5" in ans.answer
            assert ans.citations
            assert any(c.page_number == 2 and c.document_id == doc_id for c in ans.citations)

            # 5. Insufficient context detection on unrelated topic
            high_thresh_rag = RagService(
                chat_model_name=settings.GEMINI_CHAT_MODEL,
                similarity_threshold=0.92,
            )
            ans_missing = await high_thresh_rag.answer_question(
                mongo_db=db,
                question="What medieval tapestry weaving loom dimensions are described?",
                owner_id=owner_id,
                document_ids=[doc_id],
            )
            assert ans_missing.insufficient_context is True
            assert ans_missing.citations == []

    asyncio.run(_run())


@_live_gemini_only
def test_live_gemini_intelligence_summaries_insights_questions_and_comparison(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tests live Gemini brief/detailed/executive summaries, insights, questions, and comparison."""
    uri = _require_live_gemini_and_mongo_uri()
    upload_dir, _faiss_dir = _configure_temp_storage(tmp_path, monkeypatch)

    async def _run() -> None:
        async with _disposable_mongo_db(uri) as db:
            owner_id = f"live-gemini-intel-{uuid4().hex[:8]}"
            doc1_id = str(uuid4())
            doc2_id = str(uuid4())

            await _seed_live_pdf_doc(
                db,
                upload_dir,
                owner_id=owner_id,
                doc_id=doc1_id,
                filename="pilot_alpha.pdf",
                pages=[
                    (1, "Pilot Alpha tested battery storage in 2025, cutting peak grid load by 18 percent."),
                    (2, "Maintenance cost averaged 12,000 USD annually with 99.4 percent uptime."),
                ],
            )
            await _seed_live_pdf_doc(
                db,
                upload_dir,
                owner_id=owner_id,
                doc_id=doc2_id,
                filename="pilot_beta.pdf",
                pages=[
                    (1, "Pilot Beta deployed pumped hydro storage in 2026, reducing peak load by 27 percent."),
                    (2, "Capital cost was higher upfront, while uptime averaged 98.9 percent over twelve months."),
                ],
            )
            await index_document(db, doc1_id, owner_id=owner_id)
            await index_document(db, doc2_id, owner_id=owner_id)

            for stype in ("brief", "detailed", "executive"):
                s = await summarize_document(
                    mongo_db=db,
                    document_id=doc1_id,
                    summary_type=stype,
                    owner_id=owner_id,
                )
                assert s.summary.strip()
                assert s.model == settings.GEMINI_CHAT_MODEL

            ins = await extract_document_insights(
                mongo_db=db,
                document_id=doc1_id,
                owner_id=owner_id,
            )
            assert ins.main_topics
            assert ins.findings
            for f in ins.findings:
                assert all(p in (1, 2) for p in f.page_numbers)

            qs = await generate_suggested_questions(
                mongo_db=db,
                document_id=doc1_id,
                owner_id=owner_id,
            )
            assert 5 <= len(qs.questions) <= 10

            cmp_res = await compare_documents(
                mongo_db=db,
                document_ids=[doc1_id, doc2_id],
                comparison_question="Compare peak load reduction and uptime between Pilot Alpha and Pilot Beta.",
                owner_id=owner_id,
            )
            assert cmp_res.insufficient_context is False
            assert cmp_res.overview.strip()
            assert cmp_res.citations

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Offline Safety Guard Verification Tests (always run without live calls)
# ---------------------------------------------------------------------------


def test_live_gate_rejects_missing_test_mongodb_uri_and_disables_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing TEST_MONGODB_URI fails clearly and never falls back to settings.MONGODB_URI."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fixture-nonreal-gemini-token-012345")
    sentinel_prod_uri = "mongodb+srv://prod-user:prod-secret-password@cluster0.example.mongodb.net/"
    monkeypatch.setattr(settings, "MONGODB_URI", sentinel_prod_uri)

    # 1) Unset TEST_MONGODB_URI must fail, not skip or fall back
    monkeypatch.delenv("TEST_MONGODB_URI", raising=False)
    with pytest.raises(pytest.fail.Exception) as exc_missing:
        _require_live_gemini_and_mongo_uri()
    msg_missing = str(exc_missing.value)
    assert "dedicated test mongodb connection" in msg_missing.lower()
    assert "prod-secret-password" not in msg_missing
    assert sentinel_prod_uri not in msg_missing

    # 2) Whitespace-only TEST_MONGODB_URI must fail cleanly as well
    monkeypatch.setenv("TEST_MONGODB_URI", "   ")
    with pytest.raises(pytest.fail.Exception) as exc_blank:
        _require_live_gemini_and_mongo_uri()
    assert "dedicated test mongodb connection" in str(exc_blank.value).lower()
    assert sentinel_prod_uri not in str(exc_blank.value)

    # 2b) Unfilled placeholder or missing hostname must fail without exposing secrets
    monkeypatch.setenv(
        "TEST_MONGODB_URI",
        "mongodb+srv://tanmaysutrave_db_user:<db_password>@documindcluster.example.mongodb.net/",
    )
    with pytest.raises(pytest.fail.Exception) as exc_placeholder:
        _require_live_gemini_and_mongo_uri()
    assert "placeholder" in str(exc_placeholder.value).lower()
    assert "tanmaysutrave_db_user" not in str(exc_placeholder.value)

    monkeypatch.setenv("TEST_MONGODB_URI", "mongodb+srv://")
    with pytest.raises(pytest.fail.Exception) as exc_nohost:
        _require_live_gemini_and_mongo_uri()
    assert "hostname" in str(exc_nohost.value).lower()

    # Valid mongodb+srv syntax validates offline without network DNS lookups
    srv_uri = "mongodb+srv://tanmaysutrave_db_user:SafeRotatedPass99@documindcluster.example.mongodb.net/"
    monkeypatch.setenv("TEST_MONGODB_URI", srv_uri)
    assert _require_live_gemini_and_mongo_uri() == srv_uri

    # 3) Explicit valid TEST_MONGODB_URI is returned rather than settings.MONGODB_URI
    dedicated_uri = "mongodb://localhost:27017"
    monkeypatch.setenv("TEST_MONGODB_URI", dedicated_uri)
    assert _require_live_gemini_and_mongo_uri() == dedicated_uri


def test_disposable_db_name_is_unique_and_separate_from_app_databases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Generated disposable DB names are unique and isolated from documind_ai / app DB."""
    monkeypatch.setattr(settings, "MONGODB_DB_NAME", "documind_custom_app")
    names = {_generate_disposable_db_name() for _ in range(25)}
    assert len(names) == 25
    assert "documind_ai" not in names
    assert "documind_custom_app" not in names
    assert all(name.startswith("documind_live_gemini_") for name in names)


def test_disposable_mongo_db_closes_client_even_when_drop_database_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nested try/finally guarantees client.aclose() executes even if drop_database() raises."""
    events: list[str] = []

    class FakeAsyncClient:
        def __init__(self, uri: str, **_kwargs) -> None:
            self.uri = uri

        def __getitem__(self, db_name: str):
            events.append(f"db:{db_name}")
            return {"_fake_db": db_name}

        async def drop_database(self, db_name: str) -> None:
            events.append(f"drop:{db_name}")
            raise RuntimeError("Simulated drop_database failure")

        async def aclose(self) -> None:
            events.append("aclose")

    async def fake_ensure_indexes(db) -> None:
        events.append(f"ensure_indexes:{db['_fake_db']}")

    import tests.test_live_gemini_integration as live_mod

    monkeypatch.setattr(live_mod, "AsyncMongoClient", FakeAsyncClient)
    monkeypatch.setattr(live_mod, "ensure_indexes", fake_ensure_indexes)

    async def _run() -> None:
        with pytest.raises(RuntimeError, match="Simulated drop_database failure"):
            async with _disposable_mongo_db("mongodb://localhost:27017") as db:
                events.append(f"inside:{db['_fake_db']}")

    asyncio.run(_run())

    assert len(events) == 5
    assert events[0].startswith("db:documind_live_gemini_")
    assert events[1].startswith("ensure_indexes:documind_live_gemini_")
    assert events[2].startswith("inside:documind_live_gemini_")
    assert events[3].startswith("drop:documind_live_gemini_")
    assert events[4] == "aclose"
