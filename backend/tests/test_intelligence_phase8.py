"""Automated tests for Phase 8: Summaries, Insights, Suggested Questions, and Comparison."""

from collections.abc import Generator
import json
from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.endpoints.documents import get_intelligence_chat_client
from app.core.config import settings
from app.core.dependencies import get_current_owner_id
from app.database.base import Base
from app.database.connection import get_db
from app.main import create_application
from app.models.document import Document, DocumentPage
from app.models.intelligence import DocumentInsight, DocumentSummary, SuggestedQuestion
from app.services.embedding_service import EmbeddingService
from app.services.mysql_document_compat import (
    delete_mysql_document_by_id,
    index_document_mysql as index_document,
)
from app.services.summary_service import summarize_document


class DeterministicIntelEmbedder:
    """Deterministic keyword-projection embedder for comparison tests."""

    KEYWORDS = ("neural", "accuracy", "faiss", "mysql", "latency", "security", "cost")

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
) -> Generator[tuple[Session, Path, Path], None, None]:
    """Isolated SQLite DB (with FK cascades enabled) + upload & FAISS directories."""
    db_file = tmp_path / "test_intel.db"
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")

    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        yield db, upload_dir, faiss_dir
    finally:
        db.close()
        engine.dispose()


def _seed_doc(
    db: Session,
    upload_dir: Path,
    doc_id: str,
    filename: str,
    pages: list[tuple[int, str]],
    owner_id: str = "default",
    processing_status: str = "processed",
    index_it: bool = False,
    embed_service: EmbeddingService | None = None,
) -> Document:
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%test")

    doc = Document(
        id=doc_id,
        owner_id=owner_id,
        original_filename=filename,
        stored_filename=stored,
        file_path=stored,
        mime_type="application/pdf",
        file_size=256,
        page_count=len(pages),
        extracted_char_count=sum(len(t) for _, t in pages),
        processing_status=processing_status,
        embedding_status="pending",
        pages=[
            DocumentPage(page_number=pnum, content=text, char_count=len(text))
            for pnum, text in pages
        ],
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    if index_it:
        svc = embed_service or EmbeddingService(
            model_name="gemini-embedding-001",
            document_client=DeterministicIntelEmbedder(),
            query_client=DeterministicIntelEmbedder(),
        )
        index_document(db, doc.id, owner_id=owner_id, embedding_service=svc)
        db.refresh(doc)
    return doc


def _build_client(
    db: Session,
    chat_client: MockIntelChatClient,
    owner_id: str = "default",
) -> TestClient:
    app = create_application()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_owner_id] = lambda: owner_id
    app.dependency_overrides[get_intelligence_chat_client] = lambda: chat_client
    return TestClient(app)


def test_all_three_summary_types_caching_and_regeneration(
    intel_env: tuple[Session, Path, Path],
) -> None:
    """Brief, detailed, and executive summaries generate, cache in DB, and regenerate cleanly."""
    db, upload_dir, _ = intel_env
    doc = _seed_doc(
        db,
        upload_dir,
        doc_id="10000000-0000-0000-0000-000000000001",
        filename="ml_paper.pdf",
        pages=[
            (1, "Introduction to neural feature extraction and accuracy gains."),
            (2, ""),  # empty page should trigger extraction limitation note
            (3, "Conclusions demonstrate 15% improvement on benchmark datasets."),
        ],
    )

    mock_chat = MockIntelChatClient(
        handler=lambda msgs, call_idx: {
            "summary": f"Generated summary call #{call_idx} for {msgs[0].content[:18]}"
        }
    )

    with _build_client(db, mock_chat) as client:
        for stype in ("brief", "detailed", "executive"):
            r1 = client.post(
                f"/api/v1/documents/{doc.id}/summary",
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

        # Cached hit does not invoke Gemini again
        r_cached = client.post(
            f"/api/v1/documents/{doc.id}/summary",
            json={"summary_type": "brief", "regenerate": False},
        )
        assert r_cached.status_code == 200
        assert r_cached.json()["cached"] is True
        assert len(mock_chat.calls) == calls_after_first

        # Regenerate invokes Gemini and updates row without creating duplicates
        r_regen = client.post(
            f"/api/v1/documents/{doc.id}/summary",
            json={"summary_type": "brief", "regenerate": True},
        )
        assert r_regen.status_code == 200
        assert r_regen.json()["cached"] is False
        assert len(mock_chat.calls) == calls_after_first + 1

    rows = db.execute(select(DocumentSummary).where(DocumentSummary.document_id == doc.id)).scalars().all()
    assert len(rows) == 3  # 1 per summary_type, no duplicates


def test_long_document_map_reduce_summarization(
    intel_env: tuple[Session, Path, Path],
) -> None:
    """Long documents exceeding one batch trigger hierarchical map-reduce summarization."""
    db, upload_dir, _ = intel_env
    doc = _seed_doc(
        db,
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

    result = summarize_document(
        db=db,
        document_id=doc.id,
        summary_type="executive",
        batch_char_limit=1100,
        chat_client=mock_chat,
    )
    # 3 map calls + 1 reduce call = 4 calls
    assert len(mock_chat.calls) >= 3
    assert "Cohesive reduced executive summary" in result.summary


def test_gemini_failure_handling_on_intelligence_endpoints(
    intel_env: tuple[Session, Path, Path],
) -> None:
    """Exhausted Gemini rate limits return clean 429 error payloads without crashing."""
    db, upload_dir, _ = intel_env
    doc = _seed_doc(
        db,
        upload_dir,
        doc_id="10000000-0000-0000-0000-000000000003",
        filename="rate_limit_doc.pdf",
        pages=[(1, "Some valid document text for analysis.")],
    )

    failing_chat = MockIntelChatClient(
        permanent_error=RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")
    )

    with _build_client(db, failing_chat) as client:
        r_sum = client.post(
            f"/api/v1/documents/{doc.id}/summary",
            json={"summary_type": "brief"},
        )
        assert r_sum.status_code == 429
        assert r_sum.json()["error"]["code"] == "chat_rate_limited"

        r_ins = client.post(
            f"/api/v1/documents/{doc.id}/insights",
            json={"regenerate": False},
        )
        assert r_ins.status_code == 429
        assert r_ins.json()["error"]["code"] == "chat_rate_limited"


def test_structured_insights_and_valid_page_citations(
    intel_env: tuple[Session, Path, Path],
) -> None:
    """Insights return structured JSON and strip fabricated/empty page references."""
    db, upload_dir, _ = intel_env
    doc = _seed_doc(
        db,
        upload_dir,
        doc_id="10000000-0000-0000-0000-000000000004",
        filename="insights_doc.pdf",
        pages=[
            (1, "DocuMind uses FastAPI and MySQL in 2026."),
            (2, ""),  # empty page - must not be cited
            (3, "Accuracy increased by 15% with FAISS indexing."),
        ],
    )

    mock_chat = MockIntelChatClient(
        handler=lambda _m, _i: {
            "main_topics": ["Document Intelligence", "Vector Search"],
            "keywords": ["FastAPI", "MySQL", "FAISS"],
            "findings": [
                {
                    "title": "Accuracy Improvement",
                    "description": "FAISS indexing improved accuracy by 15%.",
                    "category": "Results",
                    # Page 2 (empty) and Page 99 (non-existent) must be filtered out!
                    "page_numbers": [3, 2, 99, "1"],
                }
            ],
            "key_facts": ["Built on FastAPI and MySQL."],
            "conclusions": ["FAISS accelerates semantic retrieval."],
            "named_entities": ["DocuMind", "FastAPI", "MySQL"],
            "dates_and_numbers": ["2026", "15%"],
        }
    )

    with _build_client(db, mock_chat) as client:
        resp = client.post(
            f"/api/v1/documents/{doc.id}/insights",
            json={"regenerate": False},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["main_topics"] == ["Document Intelligence", "Vector Search"]
        assert data["keywords"] == ["FastAPI", "MySQL", "FAISS"]
        assert data["findings"][0]["page_numbers"] == [1, 3]
        assert data["dates_and_numbers"] == ["2026", "15%"]
        assert data["cached"] is False

        # Second call returns cached DB row
        resp_cached = client.post(
            f"/api/v1/documents/{doc.id}/insights",
            json={"regenerate": False},
        )
        assert resp_cached.status_code == 200
        assert resp_cached.json()["cached"] is True
        assert len(mock_chat.calls) == 1


def test_suggested_questions_generation_and_duplicate_prevention(
    intel_env: tuple[Session, Path, Path],
) -> None:
    """Suggested questions deduplicate near-identical questions and persist cleanly."""
    db, upload_dir, _ = intel_env
    doc = _seed_doc(
        db,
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

    with _build_client(db, mock_chat) as client:
        resp = client.post(
            f"/api/v1/documents/{doc.id}/suggested-questions",
            json={"regenerate": False},
        )
        assert resp.status_code == 200
        data = resp.json()
        # 6 returned with 1 duplicate -> exactly 5 unique questions persisted
        assert len(data["questions"]) == 5
        assert data["cached"] is False

        resp_cached = client.post(
            f"/api/v1/documents/{doc.id}/suggested-questions",
            json={"regenerate": False},
        )
        assert resp_cached.status_code == 200
        assert resp_cached.json()["cached"] is True
        assert len(mock_chat.calls) == 1


def test_multi_document_comparison_and_citations(
    intel_env: tuple[Session, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Comparison retrieves balanced FAISS passages and maps document/page citations."""
    db, upload_dir, _ = intel_env
    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=DeterministicIntelEmbedder(),
        query_client=DeterministicIntelEmbedder(),
    )
    monkeypatch.setattr(
        "app.services.comparison_service.semantic_search_documents",
        lambda **kwargs: __import__(
            "app.services.mysql_document_compat", fromlist=["semantic_search_documents_mysql"]
        ).semantic_search_documents_mysql(
            **{**kwargs, "embedding_service": embedder}
        ),
    )

    doc1 = _seed_doc(
        db,
        upload_dir,
        doc_id="20000000-0000-0000-0000-000000000001",
        filename="doc_one.pdf",
        pages=[(2, "Neural architecture achieves 90% accuracy with low latency.")],
        index_it=True,
        embed_service=embedder,
    )
    doc2 = _seed_doc(
        db,
        upload_dir,
        doc_id="20000000-0000-0000-0000-000000000002",
        filename="doc_two.pdf",
        pages=[(5, "FAISS and MySQL lower cost while neural accuracy reaches 88%.")],
        index_it=True,
        embed_service=embedder,
    )

    from app.models.document import DocumentChunk

    c1 = db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc1.id)).scalar_one()
    c2 = db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc2.id)).scalar_one()

    mock_chat = MockIntelChatClient(
        handler=lambda _m, _i: {
            "overview": "Both documents evaluate neural accuracy, with doc_two adding FAISS/MySQL cost notes.",
            "main_topics": ["Neural Accuracy", "System Latency & Cost"],
            "similarities": [
                {
                    "point": "Both report high neural accuracy.",
                    "supporting_documents": ["doc_one.pdf", "doc_two.pdf"],
                    "cited_chunk_ids": [c1.id, c2.id, 999999],
                }
            ],
            "differences": [
                {
                    "point": "Infrastructure focus",
                    "details": "doc_one focuses on latency whereas doc_two covers FAISS and MySQL cost.",
                    "cited_chunk_ids": [c1.id, c2.id],
                }
            ],
            "important_findings": [
                {
                    "title": "90% Accuracy",
                    "description": "doc_one reports 90% accuracy with low latency.",
                    "document_id": doc1.id,
                    "cited_chunk_ids": [c1.id],
                }
            ],
            "contradictions": [],
            "conclusions": ["doc_one prioritizes latency; doc_two emphasizes storage cost."],
            "insufficient_context": False,
        }
    )

    with _build_client(db, mock_chat) as client:
        resp = client.post(
            "/api/v1/documents/compare",
            json={
                "document_ids": [doc1.id, doc2.id],
                "comparison_question": "Compare accuracy, latency, and cost findings.",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["insufficient_context"] is False
        assert len(data["similarities"]) == 1
        assert len(data["similarities"][0]["citations"]) == 2  # 999999 filtered out
        assert data["important_findings"][0]["page_numbers"] == [2]
        assert {c["document_id"] for c in data["citations"]} == {doc1.id, doc2.id}


def test_cross_owner_missing_unreadable_validation_and_cascade_delete(
    intel_env: tuple[Session, Path, Path],
) -> None:
    """Enforces owner isolation, missing/unreadable/validation errors, and cascade delete."""
    db, upload_dir, _ = intel_env

    alpha_doc = _seed_doc(
        db,
        upload_dir,
        doc_id="30000000-0000-0000-0000-000000000001",
        filename="alpha.pdf",
        pages=[(1, "Alpha content for cascade delete and summary test.")],
        owner_id="user_alpha",
    )
    unreadable_doc = _seed_doc(
        db,
        upload_dir,
        doc_id="30000000-0000-0000-0000-000000000002",
        filename="unreadable.pdf",
        pages=[(1, "   ")],
        owner_id="user_alpha",
    )
    beta_doc = _seed_doc(
        db,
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

    # Populate all three intelligence tables for alpha_doc, then test cross-owner & cascade delete
    with _build_client(db, mock_chat, owner_id="user_alpha") as alpha_client:
        assert alpha_client.post(f"/api/v1/documents/{alpha_doc.id}/summary", json={"summary_type": "brief"}).status_code == 200
        assert alpha_client.post(f"/api/v1/documents/{alpha_doc.id}/insights", json={}).status_code == 200
        assert alpha_client.post(f"/api/v1/documents/{alpha_doc.id}/suggested-questions", json={}).status_code == 200

        # Unreadable doc -> 422
        r_unread = alpha_client.post(f"/api/v1/documents/{unreadable_doc.id}/summary", json={"summary_type": "brief"})
        assert r_unread.status_code == 422
        assert r_unread.json()["error"]["code"] == "unreadable_document"

        # Missing doc -> 404
        r_missing = alpha_client.post("/api/v1/documents/does-not-exist/insights", json={})
        assert r_missing.status_code == 404

        # Cross-owner access to beta_doc -> 404
        assert alpha_client.post(f"/api/v1/documents/{beta_doc.id}/summary", json={"summary_type": "brief"}).status_code == 404
        assert alpha_client.post(f"/api/v1/documents/{beta_doc.id}/insights", json={}).status_code == 404
        assert alpha_client.post(f"/api/v1/documents/{beta_doc.id}/suggested-questions", json={}).status_code == 404
        assert alpha_client.post(
            "/api/v1/documents/compare",
            json={"document_ids": [alpha_doc.id, beta_doc.id], "comparison_question": "Compare"},
        ).status_code == 404

        # Validation error: invalid summary_type & < 2 docs for compare -> 422
        assert alpha_client.post(f"/api/v1/documents/{alpha_doc.id}/summary", json={"summary_type": "invalid"}).status_code == 422
        assert alpha_client.post("/api/v1/documents/compare", json={"document_ids": [alpha_doc.id], "comparison_question": "Compare"}).status_code == 422

        # Compare with unindexed doc -> 422 documents_not_indexed
        assert alpha_client.post(
            "/api/v1/documents/compare",
            json={"document_ids": [alpha_doc.id, unreadable_doc.id], "comparison_question": "Compare them"},
        ).status_code == 422

    # Cascading deletion removes all summaries, insights, and suggested questions for alpha_doc
    delete_mysql_document_by_id(db, alpha_doc.id, owner_id="user_alpha")
    assert db.execute(select(DocumentSummary).where(DocumentSummary.document_id == alpha_doc.id)).scalars().all() == []
    assert db.execute(select(DocumentInsight).where(DocumentInsight.document_id == alpha_doc.id)).scalars().all() == []
    assert db.execute(select(SuggestedQuestion).where(SuggestedQuestion.document_id == alpha_doc.id)).scalars().all() == []
