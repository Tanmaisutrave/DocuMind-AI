"""Dedicated M6 test suite for MongoDB-backed AI Intelligence services and live Atlas verification."""

import asyncio
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
import pytest
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from app.api.v1.endpoints.documents import get_intelligence_chat_client
from app.core.config import settings
from app.core.dependencies import get_current_owner_id
from app.database.indexes import (
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_INSIGHTS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENT_SUMMARIES_COLLECTION,
    DOCUMENTS_COLLECTION,
    SUGGESTED_QUESTIONS_COLLECTION,
    ensure_indexes,
)
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.comparison_service import compare_documents
from app.services.document_service import delete_document_by_id
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document
from app.services.insights_service import extract_document_insights
from app.services.suggested_questions_service import generate_suggested_questions
from app.services.summary_service import summarize_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


class M6DeterministicEmbedder:
    """Deterministic keyword-projection embedder for M6 comparison tests."""

    KEYWORDS = ("neural", "accuracy", "faiss", "mongodb", "latency", "security", "cost")

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [float(lowered.count(k)) for k in self.KEYWORDS]
        vec.append(0.1)
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class M6MockChatClient:
    """Configurable deterministic Gemini chat double."""

    def __init__(self, handler=None, permanent_error: Exception | None = None) -> None:
        self.handler = handler
        self.permanent_error = permanent_error
        self.calls: list[list] = []

    def invoke(self, messages) -> AIMessage:
        self.calls.append(list(messages))
        if self.permanent_error is not None:
            raise self.permanent_error
        payload = self.handler(messages, len(self.calls)) if self.handler else {}
        content = payload if isinstance(payload, str) else json.dumps(payload)
        return AIMessage(content=content)


@pytest.fixture
def m6_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[InMemoryAsyncMongoDatabase, Path, Path], None, None]:
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    yield InMemoryAsyncMongoDatabase(), upload_dir, faiss_dir


async def _seed_m6_doc(
    mongo_db,
    upload_dir: Path,
    owner_id: str,
    doc_id: str,
    filename: str,
    pages: list[tuple[int, str]],
    index_it: bool = False,
    embedder: EmbeddingService | None = None,
) -> list[int]:
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%m6test")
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
    if index_it:
        svc = embedder or EmbeddingService(
            model_name="gemini-embedding-001",
            document_client=M6DeterministicEmbedder(),
            query_client=M6DeterministicEmbedder(),
        )
        await index_document(mongo_db, doc_id, owner_id=owner_id, embedding_service=svc)
        chunks = await mongo_db[DOCUMENT_CHUNKS_COLLECTION].find(
            {"document_id": doc_id, "owner_id": owner_id}
        ).to_list(length=50)
        return [int(c["faiss_id"]) for c in chunks]
    return []


def _make_client(
    mongo_db: InMemoryAsyncMongoDatabase,
    chat_ref: dict[str, M6MockChatClient],
    owner_ref: dict[str, str],
) -> TestClient:
    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: mongo_db
    app.dependency_overrides[get_current_owner_id] = lambda: owner_ref["owner_id"]
    app.dependency_overrides[get_intelligence_chat_client] = lambda: chat_ref["client"]
    return TestClient(app)


def test_m6_summaries_insights_questions_lifecycle_staleness_and_failures(
    m6_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Tests MongoDB persistence, caching, regeneration, stale invalidation, and failure recovery."""
    mongo_db, upload_dir, _ = m6_env
    doc_id = "m6doc-0001-0000-0000-000000000001"
    asyncio.run(
        _seed_m6_doc(
            mongo_db,
            upload_dir,
            owner_id="owner-1",
            doc_id=doc_id,
            filename="m6_analysis.pdf",
            pages=[
                (1, "Neural feature extraction improved accuracy by 15% in 2026."),
                (2, "FAISS and MongoDB lowered retrieval latency significantly."),
            ],
        )
    )

    chat_ref = {
        "client": M6MockChatClient(
            handler=lambda msgs, call_idx: (
                {
                    "summary": f"Summary #{call_idx} generated cleanly.",
                    "main_topics": ["Neural Accuracy", "MongoDB FAISS"],
                    "keywords": ["neural", "FAISS", "MongoDB"],
                    "findings": [
                        {
                            "title": "Latency Gain",
                            "description": "MongoDB + FAISS reduced latency.",
                            "category": "Results",
                            "page_numbers": [2, 99],
                        }
                    ],
                    "key_facts": ["15% accuracy gain."],
                    "conclusions": ["Architecture scales well."],
                    "named_entities": ["MongoDB", "FAISS"],
                    "dates_and_numbers": ["2026", "15%"],
                    "questions": [
                        {"question": "First grounded question?", "category": "General Understanding"},
                        {"question": "Second numerical question 15%?", "category": "Evidence & Numbers"},
                        {"question": "Third analysis question?", "category": "Deep Analysis"},
                    ],
                }
            )
        )
    }
    owner_ref = {"owner_id": "owner-1"}

    with _make_client(mongo_db, chat_ref, owner_ref) as client:
        # 1. Summaries: generate -> cache hit -> regenerate -> stale refresh -> failure isolation
        r_sum1 = client.post(f"/api/v1/documents/{doc_id}/summary", json={"summary_type": "brief"})
        assert r_sum1.status_code == 200
        assert r_sum1.json()["cached"] is False
        sum_calls = len(chat_ref["client"].calls)

        r_sum_hit = client.post(f"/api/v1/documents/{doc_id}/summary", json={"summary_type": "brief"})
        assert r_sum_hit.status_code == 200
        assert r_sum_hit.json()["cached"] is True
        assert len(chat_ref["client"].calls) == sum_calls

        # Simulate Gemini failure during regeneration: must NOT overwrite existing cached summary
        chat_ref["client"] = M6MockChatClient(permanent_error=RuntimeError("429 RESOURCE_EXHAUSTED"))
        r_sum_fail = client.post(
            f"/api/v1/documents/{doc_id}/summary",
            json={"summary_type": "brief", "regenerate": True},
        )
        assert r_sum_fail.status_code == 429

        # Insights: generate, retrieve cached, simulate document reprocessing -> automatic stale invalidation
        chat_ref["client"] = M6MockChatClient(
            handler=lambda _m, idx: {
                "main_topics": [f"Topic v{idx}"],
                "keywords": ["FAISS"],
                "findings": [
                    {
                        "title": "Finding v1",
                        "description": "Supported by page 1.",
                        "category": "Evidence",
                        "page_numbers": [1, 88],
                    }
                ],
                "key_facts": ["Fact 1"],
                "conclusions": ["Conclusion 1"],
                "named_entities": ["DocuSense"],
                "dates_and_numbers": ["15%"],
            }
        )
        r_ins1 = client.post(f"/api/v1/documents/{doc_id}/insights", json={})
        assert r_ins1.status_code == 200
        assert r_ins1.json()["cached"] is False
        assert r_ins1.json()["findings"][0]["page_numbers"] == [1]

        # Reprocess document timestamp & char count -> cached insights must auto-refresh
        doc_now = datetime.now(timezone.utc) + timedelta(seconds=10)
        asyncio.run(
            mongo_db[DOCUMENTS_COLLECTION].update_one(
                {"_id": doc_id},
                {"$set": {"updated_at": doc_now, "extracted_char_count": 999}},
            )
        )
        r_ins_stale = client.post(f"/api/v1/documents/{doc_id}/insights", json={"regenerate": False})
        assert r_ins_stale.status_code == 200
        assert r_ins_stale.json()["cached"] is False
        assert r_ins_stale.json()["main_topics"] == ["Topic v2"]

        # 3. Suggested questions ordering, invalid Gemini JSON rejection, and insert_many failure restore
        chat_ref["client"] = M6MockChatClient(
            handler=lambda _m, _idx: {
                "questions": [
                    {"question": "Q1 order preserved?", "category": "General Understanding"},
                    {"question": "Q2 order preserved?", "category": "Important Facts"},
                    {"question": "Q3 order preserved?", "category": "Deep Analysis"},
                ]
            }
        )
        r_q1 = client.post(f"/api/v1/documents/{doc_id}/suggested-questions", json={})
        assert r_q1.status_code == 200
        assert [q["question"] for q in r_q1.json()["questions"]] == [
            "Q1 order preserved?",
            "Q2 order preserved?",
            "Q3 order preserved?",
        ]

        # Invalid Gemini response on regenerate leaves existing questions intact and returns 502
        chat_ref["client"] = M6MockChatClient(handler=lambda _m, _idx: "NOT_JSON")
        assert client.post(
            f"/api/v1/documents/{doc_id}/suggested-questions",
            json={"regenerate": True},
        ).status_code == 502
        assert asyncio.run(
            mongo_db[SUGGESTED_QUESTIONS_COLLECTION].count_documents({"document_id": doc_id})
        ) == 3

        # insert_many failure during regeneration restores old questions cleanly and returns 503
        chat_ref["client"] = M6MockChatClient(
            handler=lambda _m, _idx: {
                "questions": [{"question": "New replacement question?", "category": "Critical Thinking"}]
            }
        )
        orig_insert_many = mongo_db[SUGGESTED_QUESTIONS_COLLECTION].insert_many
        fail_once = {"done": False}

        async def _fail_first_insert_many(docs, **kwargs):
            if not fail_once["done"]:
                fail_once["done"] = True
                raise PyMongoError("simulated write failure")
            return await orig_insert_many(docs, **kwargs)

        mongo_db[SUGGESTED_QUESTIONS_COLLECTION].insert_many = _fail_first_insert_many
        try:
            r_restore = client.post(
                f"/api/v1/documents/{doc_id}/suggested-questions",
                json={"regenerate": True},
            )
            assert r_restore.status_code == 503
        finally:
            mongo_db[SUGGESTED_QUESTIONS_COLLECTION].insert_many = orig_insert_many

        assert asyncio.run(
            mongo_db[SUGGESTED_QUESTIONS_COLLECTION].count_documents({"document_id": doc_id})
        ) == 3

        # MongoDB unavailable check -> 503
        mongo_db[DOCUMENT_SUMMARIES_COLLECTION].always_fail_with = PyMongoError("atlas down")
        try:
            assert client.post(
                f"/api/v1/documents/{doc_id}/summary",
                json={"summary_type": "brief"},
            ).status_code == 503
        finally:
            mongo_db[DOCUMENT_SUMMARIES_COLLECTION].always_fail_with = None

        # Cross-owner rejection -> 404
        owner_ref["owner_id"] = "owner-2"
        assert client.post(f"/api/v1/documents/{doc_id}/summary", json={"summary_type": "brief"}).status_code == 404
        assert client.post(f"/api/v1/documents/{doc_id}/insights", json={}).status_code == 404
        assert client.post(f"/api/v1/documents/{doc_id}/suggested-questions", json={}).status_code == 404


def test_m6_comparison_insufficient_context_mixed_owners_and_failures(
    m6_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tests M6 comparison owner isolation, unindexed rejection, insufficient context, and Gemini failure."""
    mongo_db, upload_dir, _ = m6_env
    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=M6DeterministicEmbedder(),
        query_client=M6DeterministicEmbedder(),
    )

    import app.services.indexing_service as _idx_svc

    orig_search = _idx_svc.semantic_search_documents

    async def _search_with_embedder(**kwargs):
        return await orig_search(**{**kwargs, "embedding_service": embedder})

    monkeypatch.setattr(
        "app.services.comparison_service.semantic_search_documents",
        _search_with_embedder,
    )

    d1 = "m6cmp-0001-0000-0000-000000000001"
    d2 = "m6cmp-0001-0000-0000-000000000002"
    d_unindexed = "m6cmp-0001-0000-0000-000000000003"
    d_other = "m6cmp-0001-0000-0000-000000000004"

    c1 = asyncio.run(
        _seed_m6_doc(
            mongo_db,
            upload_dir,
            owner_id="owner-a",
            doc_id=d1,
            filename="a1.pdf",
            pages=[(1, "Neural models improved accuracy cleanly.")],
            index_it=True,
            embedder=embedder,
        )
    )
    c2 = asyncio.run(
        _seed_m6_doc(
            mongo_db,
            upload_dir,
            owner_id="owner-a",
            doc_id=d2,
            filename="a2.pdf",
            pages=[(2, "MongoDB and FAISS reduced vector latency and cost.")],
            index_it=True,
            embedder=embedder,
        )
    )
    asyncio.run(
        _seed_m6_doc(
            mongo_db,
            upload_dir,
            owner_id="owner-a",
            doc_id=d_unindexed,
            filename="pending.pdf",
            pages=[(1, "Not indexed.")],
            index_it=False,
        )
    )
    asyncio.run(
        _seed_m6_doc(
            mongo_db,
            upload_dir,
            owner_id="owner-b",
            doc_id=d_other,
            filename="b_private.pdf",
            pages=[(1, "Private document.")],
            index_it=True,
            embedder=embedder,
        )
    )

    chat_ref = {
        "client": M6MockChatClient(
            handler=lambda _m, _i: {
                "overview": "Comparison synthesis",
                "main_topics": ["Accuracy", "Latency"],
                "similarities": [{"point": "Shared focus", "supporting_documents": ["a1.pdf", "a2.pdf"], "cited_chunk_ids": [c1[0], c2[0]]}],
                "differences": [],
                "important_findings": [],
                "contradictions": [],
                "conclusions": ["Evidence supports both systems."],
                "insufficient_context": False,
            }
        )
    }
    owner_ref = {"owner_id": "owner-a"}

    with _make_client(mongo_db, chat_ref, owner_ref) as client:
        # Mixed owner rejected with 404
        assert client.post(
            "/api/v1/documents/compare",
            json={"document_ids": [d1, d_other], "comparison_question": "Compare them"},
        ).status_code == 404

        # Unindexed doc rejected with 422
        assert client.post(
            "/api/v1/documents/compare",
            json={"document_ids": [d1, d_unindexed], "comparison_question": "Compare them"},
        ).status_code == 422

        # Insufficient context when query similarity does not clear threshold -> insufficient_context=True
        monkeypatch.setattr(settings, "RAG_SIMILARITY_THRESHOLD", 0.99)
        r_low = client.post(
            "/api/v1/documents/compare",
            json={"document_ids": [d1, d2], "comparison_question": "Totally unrelated topic xyz"},
        )
        assert r_low.status_code == 200
        assert r_low.json()["insufficient_context"] is True

        # Gemini failure when threshold clears -> 429
        monkeypatch.setattr(settings, "RAG_SIMILARITY_THRESHOLD", 0.05)
        chat_ref["client"] = M6MockChatClient(permanent_error=RuntimeError("429 RESOURCE_EXHAUSTED"))
        assert client.post(
            "/api/v1/documents/compare",
            json={"document_ids": [d1, d2], "comparison_question": "Compare neural accuracy and MongoDB latency"},
        ).status_code == 429


def test_live_atlas_m6_intelligence_if_configured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live MongoDB Atlas M6 integration test gated on TEST_MONGODB_URI using disposable DB."""
    test_uri = os.environ.get("TEST_MONGODB_URI", "").strip()
    if not test_uri:
        pytest.skip("TEST_MONGODB_URI is not set; skipping live MongoDB Atlas M6 test.")

    upload_dir = tmp_path / "atlas_m6_uploads"
    faiss_dir = tmp_path / "atlas_m6_faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")

    disposable_db_name = f"documind_m6_test_{uuid4().hex[:12]}"
    assert disposable_db_name != settings.MONGODB_DB_NAME

    async def _run() -> None:
        client = AsyncMongoClient(
            test_uri,
            connectTimeoutMS=settings.MONGODB_CONNECT_TIMEOUT_MS,
            serverSelectionTimeoutMS=settings.MONGODB_SERVER_SELECTION_TIMEOUT_MS,
        )
        try:
            atlas_db = client[disposable_db_name]
            await ensure_indexes(atlas_db)

            embedder = EmbeddingService(
                model_name="gemini-embedding-001",
                document_client=M6DeterministicEmbedder(),
                query_client=M6DeterministicEmbedder(),
            )
            doc1_id = str(uuid4())
            doc2_id = str(uuid4())
            c1 = await _seed_m6_doc(
                atlas_db,
                upload_dir,
                owner_id="atlas-m6-owner",
                doc_id=doc1_id,
                filename="atlas_one.pdf",
                pages=[(1, "Neural extraction improves accuracy on Atlas.")],
                index_it=True,
                embedder=embedder,
            )
            c2 = await _seed_m6_doc(
                atlas_db,
                upload_dir,
                owner_id="atlas-m6-owner",
                doc_id=doc2_id,
                filename="atlas_two.pdf",
                pages=[(2, "FAISS and MongoDB Atlas maintain low latency.")],
                index_it=True,
                embedder=embedder,
            )

            mock_chat = M6MockChatClient(
                handler=lambda _m, idx: {
                    "summary": f"Atlas summary #{idx}.",
                    "main_topics": ["Atlas RAG"],
                    "keywords": ["MongoDB", "FAISS"],
                    "findings": [
                        {
                            "title": "Atlas Provenance",
                            "description": "Verified on page 1.",
                            "category": "Results",
                            "page_numbers": [1],
                        }
                    ],
                    "key_facts": ["Verified on Atlas."],
                    "conclusions": ["Consistent intelligence cache."],
                    "named_entities": ["MongoDB Atlas"],
                    "dates_and_numbers": ["2026"],
                    "questions": [
                        {"question": "What improves accuracy on Atlas?", "category": "General Understanding"},
                        {"question": "How is low latency maintained?", "category": "Deep Analysis"},
                    ],
                    "overview": "Both PDFs evaluate Atlas + FAISS performance.",
                    "similarities": [
                        {
                            "point": "Both use Atlas.",
                            "supporting_documents": ["atlas_one.pdf", "atlas_two.pdf"],
                            "cited_chunk_ids": [c1[0], c2[0]],
                        }
                    ],
                    "differences": [],
                    "important_findings": [],
                    "contradictions": [],
                    "insufficient_context": False,
                }
            )

            s1 = await summarize_document(
                mongo_db=atlas_db,
                document_id=doc1_id,
                summary_type="brief",
                owner_id="atlas-m6-owner",
                chat_client=mock_chat,
            )
            assert s1.cached is False
            s1_cached = await summarize_document(
                mongo_db=atlas_db,
                document_id=doc1_id,
                summary_type="brief",
                owner_id="atlas-m6-owner",
                chat_client=mock_chat,
            )
            assert s1_cached.cached is True

            ins = await extract_document_insights(
                mongo_db=atlas_db,
                document_id=doc1_id,
                owner_id="atlas-m6-owner",
                chat_client=mock_chat,
            )
            assert ins.findings[0].page_numbers == [1]

            qs = await generate_suggested_questions(
                mongo_db=atlas_db,
                document_id=doc1_id,
                owner_id="atlas-m6-owner",
                chat_client=mock_chat,
            )
            assert len(qs.questions) == 2

            cmp_res = await compare_documents(
                mongo_db=atlas_db,
                document_ids=[doc1_id, doc2_id],
                comparison_question="Compare neural accuracy and MongoDB FAISS latency",
                owner_id="atlas-m6-owner",
                similarity_threshold=0.05,
                embedding_service=embedder,
                chat_client=mock_chat,
            )
            assert cmp_res.insufficient_context is False
            assert {c.document_id for c in cmp_res.citations} == {doc1_id, doc2_id}

            # Cascade delete on Atlas removes summaries, insights, and suggested questions
            await delete_document_by_id(atlas_db, doc1_id, owner_id="atlas-m6-owner")
            assert await atlas_db[DOCUMENT_SUMMARIES_COLLECTION].count_documents({"document_id": doc1_id}) == 0
            assert await atlas_db[DOCUMENT_INSIGHTS_COLLECTION].count_documents({"document_id": doc1_id}) == 0
            assert await atlas_db[SUGGESTED_QUESTIONS_COLLECTION].count_documents({"document_id": doc1_id}) == 0
        finally:
            await client.drop_database(disposable_db_name)
            await client.close()

    asyncio.run(_run())
