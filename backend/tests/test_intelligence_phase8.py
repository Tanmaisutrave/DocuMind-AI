"""Automated tests for Phase 8 AI intelligence features on MongoDB."""

import asyncio
from collections.abc import Generator
from datetime import datetime, timezone
import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
import pytest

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
)
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.document_service import delete_document_by_id
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document
from app.services.summary_service import summarize_document
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


class DeterministicIntelEmbedder:
    """Deterministic keyword-projection embedder for comparison tests."""

    KEYWORDS = ("neural", "accuracy", "faiss", "mongodb", "latency", "security", "cost")

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [float(lowered.count(k)) for k in self.KEYWORDS]
        vec.append(0.05)
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class MockIntelChatClient:
    """Configurable mock Gemini client returning deterministic JSON or simulated errors."""

    def __init__(self, handler=None, permanent_error: Exception | None = None) -> None:
        self.calls: list[list] = []
        self.handler = handler
        self.permanent_error = permanent_error

    def invoke(self, messages) -> AIMessage:
        self.calls.append(list(messages))
        if self.permanent_error is not None:
            raise self.permanent_error
        payload = self.handler(messages, len(self.calls)) if self.handler else {}
        content = payload if isinstance(payload, str) else json.dumps(payload)
        return AIMessage(content=content)


@pytest.fixture
def intel_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[InMemoryAsyncMongoDatabase, Path, Path], None, None]:
    """Isolated MongoDB test double + upload & FAISS directories."""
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


def _seed_doc(
    mongo_db: InMemoryAsyncMongoDatabase,
    upload_dir: Path,
    doc_id: str,
    filename: str,
    pages: list[tuple[int, str]],
    owner_id: str = "default",
    processing_status: str = "processed",
    index_it: bool = False,
    embed_service: EmbeddingService | None = None,
) -> str:
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%test")
    now = datetime.now(timezone.utc)

    asyncio.run(
        mongo_db[DOCUMENTS_COLLECTION].insert_one(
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
                "processing_status": processing_status,
                "embedding_status": "pending",
                "embedding_model": None,
                "chunk_count": 0,
                "error_message": None,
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
                    "created_at": now,
                }
                for pnum, text in pages
            ]
        )
    )

    if index_it:
        svc = embed_service or EmbeddingService(
            model_name="gemini-embedding-001",
            document_client=DeterministicIntelEmbedder(),
            query_client=DeterministicIntelEmbedder(),
        )
        asyncio.run(index_document(mongo_db, doc_id, owner_id=owner_id, embedding_service=svc))
    return doc_id


def _build_client(
    mongo_db: InMemoryAsyncMongoDatabase,
    chat_client: MockIntelChatClient,
    owner_id: str = "default",
) -> TestClient:
    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: mongo_db
    app.dependency_overrides[get_current_owner_id] = lambda: owner_id
    app.dependency_overrides[get_intelligence_chat_client] = lambda: chat_client
    return TestClient(app)


def test_all_three_summary_types_caching_and_regeneration(
    intel_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Brief, detailed, and executive summaries generate, cache in MongoDB, and regenerate."""
    mongo_db, upload_dir, _ = intel_env
    doc_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="10000000-0000-0000-0000-000000000001",
        filename="ml_paper.pdf",
        pages=[
            (1, "Introduction to neural feature extraction and accuracy gains."),
            (2, ""),
            (3, "Conclusions demonstrate 15% improvement on benchmark datasets."),
        ],
    )

    mock_chat = MockIntelChatClient(
        handler=lambda msgs, call_idx: {
            "summary": f"Generated summary call #{call_idx} for {msgs[0].content[:18]}"
        }
    )

    with _build_client(mongo_db, mock_chat) as client:
        for stype in ("brief", "detailed", "executive"):
            r1 = client.post(
                f"/api/v1/documents/{doc_id}/summary",
                json={"summary_type": stype, "regenerate": False},
            )
            assert r1.status_code == 200
            d1 = r1.json()
            assert d1["summary_type"] == stype
            assert d1["cached"] is False
            assert d1["limitations_note"] is not None
            assert "1 of 3 pages" in d1["limitations_note"]

        calls_after_first = len(mock_chat.calls)
        assert calls_after_first == 3

        r_cached = client.post(
            f"/api/v1/documents/{doc_id}/summary",
            json={"summary_type": "brief", "regenerate": False},
        )
        assert r_cached.status_code == 200
        assert r_cached.json()["cached"] is True
        assert len(mock_chat.calls) == calls_after_first

        r_regen = client.post(
            f"/api/v1/documents/{doc_id}/summary",
            json={"summary_type": "brief", "regenerate": True},
        )
        assert r_regen.status_code == 200
        assert r_regen.json()["cached"] is False
        assert len(mock_chat.calls) == calls_after_first + 1

    rows = asyncio.run(
        mongo_db[DOCUMENT_SUMMARIES_COLLECTION].find({"document_id": doc_id}).to_list(length=10)
    )
    assert len(rows) == 3


def test_long_document_map_reduce_summarization(
    intel_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Long documents exceeding one batch trigger hierarchical map-reduce summarization."""
    mongo_db, upload_dir, _ = intel_env
    doc_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="10000000-0000-0000-0000-000000000002",
        filename="long_report.pdf",
        pages=[
            (1, "Section one discusses data ingestion. " * 25),
            (2, "Section two discusses vector indexing. " * 25),
            (3, "Section three discusses final evaluation. " * 25),
        ],
    )

    mock_chat = MockIntelChatClient(
        handler=lambda msgs, idx: (
            {"summary": "Cohesive reduced executive summary across all sections."}
            if "Section Summaries:" in msgs[1].content
            else {"section_summary": f"Mapped section summary #{idx}."}
        )
    )

    result = asyncio.run(
        summarize_document(
            mongo_db=mongo_db,
            document_id=doc_id,
            summary_type="executive",
            owner_id="default",
            batch_char_limit=1100,
            chat_client=mock_chat,
        )
    )
    assert len(mock_chat.calls) >= 3
    assert "Cohesive reduced executive summary" in result.summary


def test_gemini_failure_handling_on_intelligence_endpoints(
    intel_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Exhausted Gemini rate limits return clean 429 error payloads without crashing."""
    mongo_db, upload_dir, _ = intel_env
    doc_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="10000000-0000-0000-0000-000000000003",
        filename="rate_limit_doc.pdf",
        pages=[(1, "Some valid document text for analysis.")],
    )

    failing_chat = MockIntelChatClient(
        permanent_error=RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")
    )

    with _build_client(mongo_db, failing_chat) as client:
        r_sum = client.post(
            f"/api/v1/documents/{doc_id}/summary",
            json={"summary_type": "brief"},
        )
        assert r_sum.status_code == 429
        assert r_sum.json()["error"]["code"] == "chat_rate_limited"

        r_ins = client.post(
            f"/api/v1/documents/{doc_id}/insights",
            json={"regenerate": False},
        )
        assert r_ins.status_code == 429
        assert r_ins.json()["error"]["code"] == "chat_rate_limited"


def test_structured_insights_and_valid_page_citations(
    intel_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Insights return structured JSON and strip fabricated/empty page references."""
    mongo_db, upload_dir, _ = intel_env
    doc_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="10000000-0000-0000-0000-000000000004",
        filename="insights_doc.pdf",
        pages=[
            (1, "DocuSense uses FastAPI and MongoDB in 2026."),
            (2, ""),
            (3, "Accuracy increased by 15% with FAISS indexing."),
        ],
    )

    mock_chat = MockIntelChatClient(
        handler=lambda _m, _i: {
            "main_topics": ["Document Intelligence", "Vector Search"],
            "keywords": ["FastAPI", "MongoDB", "FAISS"],
            "findings": [
                {
                    "title": "Accuracy Improvement",
                    "description": "FAISS indexing improved accuracy by 15%.",
                    "category": "Results",
                    "page_numbers": [3, 2, 99, "1"],
                }
            ],
            "key_facts": ["Built on FastAPI and MongoDB."],
            "conclusions": ["FAISS accelerates semantic retrieval."],
            "named_entities": ["DocuSense", "FastAPI", "MongoDB"],
            "dates_and_numbers": ["2026", "15%"],
        }
    )

    with _build_client(mongo_db, mock_chat) as client:
        resp = client.post(
            f"/api/v1/documents/{doc_id}/insights",
            json={"regenerate": False},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["main_topics"] == ["Document Intelligence", "Vector Search"]
        assert data["keywords"] == ["FastAPI", "MongoDB", "FAISS"]
        assert data["findings"][0]["page_numbers"] == [1, 3]
        assert data["dates_and_numbers"] == ["2026", "15%"]
        assert data["cached"] is False

        resp_cached = client.post(
            f"/api/v1/documents/{doc_id}/insights",
            json={"regenerate": False},
        )
        assert resp_cached.status_code == 200
        assert resp_cached.json()["cached"] is True
        assert len(mock_chat.calls) == 1


def test_suggested_questions_generation_and_duplicate_prevention(
    intel_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Suggested questions deduplicate near-identical questions and persist cleanly."""
    mongo_db, upload_dir, _ = intel_env
    doc_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="10000000-0000-0000-0000-000000000005",
        filename="questions_doc.pdf",
        pages=[(1, "Neural networks achieved 92% F1 score using 4 layers in 2026.")],
    )

    mock_chat = MockIntelChatClient(
        handler=lambda _m, _i: {
            "questions": [
                {"question": "What F1 score did the neural network achieve?", "category": "Evidence & Numbers"},
                {"question": "  what f1 score did the neural network achieve  ", "category": "Important Facts"},
                {"question": "How many layers were used in the architecture?", "category": "Important Facts"},
                {"question": "What is the overall objective of this document?", "category": "General Understanding"},
                {"question": "Why does depth influence model generalization here?", "category": "Deep Analysis"},
                {"question": "What limitations might affect deploying this in production?", "category": "Critical Thinking"},
            ]
        }
    )

    with _build_client(mongo_db, mock_chat) as client:
        resp = client.post(
            f"/api/v1/documents/{doc_id}/suggested-questions",
            json={"regenerate": False},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["questions"]) == 5
        assert data["cached"] is False

        resp_cached = client.post(
            f"/api/v1/documents/{doc_id}/suggested-questions",
            json={"regenerate": False},
        )
        assert resp_cached.status_code == 200
        assert resp_cached.json()["cached"] is True
        assert len(mock_chat.calls) == 1


def test_multi_document_comparison_and_citations(
    intel_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Comparison retrieves balanced FAISS passages via M4 and maps document/page citations."""
    mongo_db, upload_dir, _ = intel_env
    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=DeterministicIntelEmbedder(),
        query_client=DeterministicIntelEmbedder(),
    )

    import app.services.indexing_service as _idx_svc

    orig_search = _idx_svc.semantic_search_documents

    async def _search_with_embedder(**kwargs):
        return await orig_search(**{**kwargs, "embedding_service": embedder})

    monkeypatch.setattr(
        "app.services.comparison_service.semantic_search_documents",
        _search_with_embedder,
    )

    doc1_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="20000000-0000-0000-0000-000000000001",
        filename="doc_one.pdf",
        pages=[(2, "Neural architecture achieves 90% accuracy with low latency.")],
        index_it=True,
        embed_service=embedder,
    )
    doc2_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="20000000-0000-0000-0000-000000000002",
        filename="doc_two.pdf",
        pages=[(5, "FAISS and MongoDB lower cost while neural accuracy reaches 88%.")],
        index_it=True,
        embed_service=embedder,
    )

    c1 = asyncio.run(
        mongo_db[DOCUMENT_CHUNKS_COLLECTION].find_one({"document_id": doc1_id})
    )
    c2 = asyncio.run(
        mongo_db[DOCUMENT_CHUNKS_COLLECTION].find_one({"document_id": doc2_id})
    )
    assert c1 is not None and c2 is not None
    c1_fid = int(c1["faiss_id"])
    c2_fid = int(c2["faiss_id"])

    mock_chat = MockIntelChatClient(
        handler=lambda _m, _i: {
            "overview": "Both documents evaluate neural accuracy, with doc_two adding FAISS/MongoDB cost notes.",
            "main_topics": ["Neural Accuracy", "System Latency & Cost"],
            "similarities": [
                {
                    "point": "Both report high neural accuracy.",
                    "supporting_documents": ["doc_one.pdf", "doc_two.pdf"],
                    "cited_chunk_ids": [c1_fid, c2_fid, 999999],
                }
            ],
            "differences": [
                {
                    "point": "Infrastructure focus",
                    "details": "doc_one focuses on latency whereas doc_two covers FAISS and MongoDB cost.",
                    "cited_chunk_ids": [c1_fid, c2_fid],
                }
            ],
            "important_findings": [
                {
                    "title": "90% Accuracy",
                    "description": "doc_one reports 90% accuracy with low latency.",
                    "document_id": doc1_id,
                    "cited_chunk_ids": [c1_fid],
                }
            ],
            "contradictions": [],
            "conclusions": ["doc_one prioritizes latency; doc_two emphasizes storage cost."],
            "insufficient_context": False,
        }
    )

    with _build_client(mongo_db, mock_chat) as client:
        resp = client.post(
            "/api/v1/documents/compare",
            json={
                "document_ids": [doc1_id, doc2_id],
                "comparison_question": "Compare accuracy, latency, and cost findings.",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["insufficient_context"] is False
        assert len(data["similarities"]) == 1
        assert len(data["similarities"][0]["citations"]) == 2
        assert data["important_findings"][0]["page_numbers"] == [2]
        assert {c["document_id"] for c in data["citations"]} == {doc1_id, doc2_id}


def test_cross_owner_missing_unreadable_validation_and_cascade_delete(
    intel_env: tuple[InMemoryAsyncMongoDatabase, Path, Path],
) -> None:
    """Enforces owner isolation, missing/unreadable/validation errors, and MongoDB cascade delete."""
    mongo_db, upload_dir, _ = intel_env

    alpha_doc_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="30000000-0000-0000-0000-000000000001",
        filename="alpha.pdf",
        pages=[(1, "Alpha content for cascade delete and summary test.")],
        owner_id="user_alpha",
    )
    unreadable_doc_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="30000000-0000-0000-0000-000000000002",
        filename="unreadable.pdf",
        pages=[(1, "   ")],
        owner_id="user_alpha",
    )
    beta_doc_id = _seed_doc(
        mongo_db,
        upload_dir,
        doc_id="30000000-0000-0000-0000-000000000003",
        filename="beta_secret.pdf",
        pages=[(1, "Beta confidential text.")],
        owner_id="user_beta",
    )

    mock_chat = MockIntelChatClient(
        handler=lambda _m, _i: {
            "summary": "Alpha summary.",
            "main_topics": ["Alpha"],
            "keywords": ["Alpha"],
            "findings": [],
            "key_facts": [],
            "conclusions": [],
            "named_entities": [],
            "dates_and_numbers": [],
            "questions": [
                {"question": "What does alpha contain?", "category": "General Understanding"}
            ],
        }
    )

    with _build_client(mongo_db, mock_chat, owner_id="user_alpha") as alpha_client:
        assert alpha_client.post(f"/api/v1/documents/{alpha_doc_id}/summary", json={"summary_type": "brief"}).status_code == 200
        assert alpha_client.post(f"/api/v1/documents/{alpha_doc_id}/insights", json={}).status_code == 200
        assert alpha_client.post(f"/api/v1/documents/{alpha_doc_id}/suggested-questions", json={}).status_code == 200

        r_unread = alpha_client.post(f"/api/v1/documents/{unreadable_doc_id}/summary", json={"summary_type": "brief"})
        assert r_unread.status_code == 422
        assert r_unread.json()["error"]["code"] == "unreadable_document"

        r_missing = alpha_client.post("/api/v1/documents/does-not-exist/insights", json={})
        assert r_missing.status_code == 404

        assert alpha_client.post(f"/api/v1/documents/{beta_doc_id}/summary", json={"summary_type": "brief"}).status_code == 404
        assert alpha_client.post(f"/api/v1/documents/{beta_doc_id}/insights", json={}).status_code == 404
        assert alpha_client.post(f"/api/v1/documents/{beta_doc_id}/suggested-questions", json={}).status_code == 404
        assert alpha_client.post(
            "/api/v1/documents/compare",
            json={"document_ids": [alpha_doc_id, beta_doc_id], "comparison_question": "Compare"},
        ).status_code == 404

        assert alpha_client.post(f"/api/v1/documents/{alpha_doc_id}/summary", json={"summary_type": "invalid"}).status_code == 422
        assert alpha_client.post("/api/v1/documents/compare", json={"document_ids": [alpha_doc_id], "comparison_question": "Compare"}).status_code == 422

        assert alpha_client.post(
            "/api/v1/documents/compare",
            json={"document_ids": [alpha_doc_id, unreadable_doc_id], "comparison_question": "Compare them"},
        ).status_code == 422

    # Cascading MongoDB deletion removes all summaries, insights, and suggested questions for alpha_doc_id
    asyncio.run(delete_document_by_id(mongo_db, alpha_doc_id, owner_id="user_alpha"))
    assert asyncio.run(mongo_db[DOCUMENT_SUMMARIES_COLLECTION].count_documents({"document_id": alpha_doc_id})) == 0
    assert asyncio.run(mongo_db[DOCUMENT_INSIGHTS_COLLECTION].count_documents({"document_id": alpha_doc_id})) == 0
    assert asyncio.run(mongo_db[SUGGESTED_QUESTIONS_COLLECTION].count_documents({"document_id": alpha_doc_id})) == 0
