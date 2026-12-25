"""Phase 10 tests: production guardrails, concurrency locks, pagination, and full 20-step E2E journey."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.endpoints.chat import get_rag_service
from app.api.v1.endpoints.documents import get_intelligence_chat_client
from app.core.config import Settings, settings
from app.core.exceptions import AppException
from app.database.base import Base
from app.database.connection import get_db
from app.database.indexes import DOCUMENT_CHUNKS_COLLECTION
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.models.document import DocumentChunk
from app.services.auth_service import reset_login_rate_limits
from app.services.embedding_service import EmbeddingService
from app.services.rag_service import RagService
from app.services.vector_service import add_vectors_to_index, load_owner_index, search_owner_index
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase
from tests.test_documents_upload import _build_sample_pdf_bytes


class DeterministicE2EEmbedder:
    """Deterministic keyword-projection embedder for E2E journey verification."""

    KEYWORDS = ("neural", "accuracy", "faiss", "mysql", "latency", "vector", "report")

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [float(lowered.count(k)) for k in self.KEYWORDS]
        vec.append(0.1)
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class DeterministicE2EChatClient:
    """Routes mock Gemini JSON payloads according to prompt intent."""

    def __init__(self, db: Session, fake_mongo: InMemoryAsyncMongoDatabase | None = None) -> None:
        self.db = db
        self.fake_mongo = fake_mongo

    def invoke(self, messages) -> AIMessage:
        sys_text = str(messages[0].content)
        human_text = str(messages[1].content)

        if "summarization assistant" in sys_text.lower() or "section summaries" in sys_text.lower():
            return AIMessage(
                content=json.dumps(
                    {"summary": "Brief factual summary of neural accuracy and FAISS vector search."}
                )
            )

        if "information extraction engine" in sys_text.lower():
            return AIMessage(
                content=json.dumps(
                    {
                        "main_topics": ["Neural Accuracy", "FAISS Search"],
                        "keywords": ["neural", "FAISS", "accuracy"],
                        "findings": [
                            {
                                "title": "Accuracy Gain",
                                "description": "Neural extraction improved accuracy by 15%.",
                                "category": "Results",
                                "page_numbers": [1, 2],
                            }
                        ],
                        "key_facts": ["15% accuracy gain."],
                        "conclusions": ["FAISS supports fast grounded retrieval."],
                        "named_entities": ["FAISS"],
                        "dates_and_numbers": ["15%"],
                    }
                )
            )

        if "question generator" in sys_text.lower():
            return AIMessage(
                content=json.dumps(
                    {
                        "questions": [
                            {"question": "What accuracy improvement was observed?", "category": "Evidence & Numbers"},
                            {"question": "How does FAISS support document search?", "category": "General Understanding"},
                            {"question": "What methodology produced the accuracy gain?", "category": "Important Facts"},
                            {"question": "How do the two phases interact conceptually?", "category": "Deep Analysis"},
                            {"question": "What limitations affect scaling this approach?", "category": "Critical Thinking"},
                        ]
                    }
                )
            )

        if "comparison analyst" in sys_text.lower():
            chunk_ids: list[int] = []
            if self.fake_mongo is not None:
                chunk_ids = [
                    int(d["faiss_id"])
                    for d in self.fake_mongo[DOCUMENT_CHUNKS_COLLECTION].docs
                    if "faiss_id" in d
                ]
            if not chunk_ids:
                chunk_ids = [
                    int(r) for r in self.db.execute(select(DocumentChunk.id)).scalars().all()
                ]
            return AIMessage(
                content=json.dumps(
                    {
                        "overview": "Both documents analyze retrieval accuracy and vector latency.",
                        "main_topics": ["Accuracy", "Vector Latency"],
                        "similarities": [
                            {
                                "point": "Both evaluate vector retrieval.",
                                "supporting_documents": ["doc_one.pdf", "doc_two.pdf"],
                                "cited_chunk_ids": chunk_ids[:2],
                            }
                        ],
                        "differences": [
                            {
                                "point": "Focus area",
                                "details": "First PDF measures accuracy; second measures MySQL latency.",
                                "cited_chunk_ids": chunk_ids[:2],
                            }
                        ],
                        "important_findings": [],
                        "contradictions": [],
                        "conclusions": ["Combining FAISS and MySQL balances speed and metadata safety."],
                        "insufficient_context": False,
                    }
                )
            )

        # Default: RAG QA prompt
        chunk_ids: list[int] = []
        if self.fake_mongo is not None:
            chunk_ids = [
                int(d["faiss_id"])
                for d in self.fake_mongo[DOCUMENT_CHUNKS_COLLECTION].docs
                if "faiss_id" in d
            ]
        if not chunk_ids:
            chunk_ids = [
                int(r) for r in self.db.execute(select(DocumentChunk.id)).scalars().all()
            ]
        if "Page" in human_text or "<source" in human_text:
            return AIMessage(
                content=json.dumps(
                    {
                        "answer": "Neural feature extraction improved accuracy by 15%.",
                        "cited_chunk_ids": chunk_ids[:1],
                        "insufficient_context": False,
                    }
                )
            )
        return AIMessage(
            content=json.dumps(
                {
                    "answer": "Insufficient context.",
                    "cited_chunk_ids": [],
                    "insufficient_context": True,
                }
            )
        )


def test_production_settings_enforce_secret_key_debug_false_and_mysql() -> None:
    """Production mode refuses DEBUG=True, missing/weak SECRET_KEY, and SQLite."""
    with pytest.raises(ValueError, match="DEBUG must be false"):
        Settings(
            ENVIRONMENT="production",
            DEBUG=True,
            SECRET_KEY="a" * 48,
            DATABASE_URL="mysql+pymysql://u:p@localhost:3306/documind_ai",
        )

    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(
            ENVIRONMENT="production",
            DEBUG=False,
            DATABASE_URL="mysql+pymysql://u:p@localhost:3306/documind_ai",
        )

    with pytest.raises(ValueError, match="MySQL"):
        Settings(
            ENVIRONMENT="production",
            DEBUG=False,
            SECRET_KEY="x" * 48,
            DATABASE_URL="sqlite:///./local.db",
        )

    prod_cfg = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        SECRET_KEY="z" * 48,
        DATABASE_URL="mysql+pymysql://u:p@localhost:3306/documind_ai",
        MONGODB_URI="mongodb://localhost:27017",
    )
    assert prod_cfg.SQL_ECHO is False


def test_faiss_concurrent_updates_and_blank_owner_rejection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Per-owner RLock prevents lost updates during concurrent FAISS writes, and rejects blank owners."""
    faiss_dir = tmp_path / "faiss_concurrent"
    faiss_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))

    with pytest.raises(AppException) as exc_info:
        add_vectors_to_index("", "gemini-embedding-001", [1], [[1.0, 0.0]])
    assert exc_info.value.code == "invalid_owner"

    def write_worker(batch_id: int) -> None:
        cid = batch_id + 1
        vec = [1.0, float(batch_id) * 0.1, 0.2]
        add_vectors_to_index("owner-concurrent", "gemini-embedding-001", [cid], [vec])

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(write_worker, range(12)))

    index, meta = load_owner_index("owner-concurrent")
    assert index is not None and index.ntotal == 12
    assert meta is not None and meta.dimension == 3
    hits = search_owner_index("owner-concurrent", [1.0, 0.5, 0.2], top_k=5)
    assert len(hits) == 5


def test_complete_20_step_authenticated_user_journey(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercises all 20 journey steps end-to-end with isolated DB, FAISS, and mocked Gemini."""
    reset_login_rate_limits()
    db_file = tmp_path / "journey.db"
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-placeholder-for-mock-di")
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")

    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    fake_mongo = InMemoryAsyncMongoDatabase()
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=DeterministicE2EEmbedder(),
        query_client=DeterministicE2EEmbedder(),
    )
    chat_double = DeterministicE2EChatClient(db, fake_mongo=fake_mongo)
    rag = RagService(
        chat_model_name="gemini-3.6-flash",
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=chat_double,
    )

    # Patch EmbeddingService used by upload auto-index + comparison retrieval
    monkeypatch.setattr(
        "app.services.indexing_service.EmbeddingService",
        lambda *a, **kw: embedder,
    )

    app = create_application()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_mongo_database] = lambda: fake_mongo
    app.dependency_overrides[get_rag_service] = lambda: rag
    app.dependency_overrides[get_intelligence_chat_client] = lambda: chat_double

    try:
        with TestClient(app) as client:
            # 1-2. Register & Log in User 1
            assert client.post(
                "/api/v1/auth/register",
                json={"full_name": "User One", "email": "u1@documind.ai", "password": "Password123!"},
            ).status_code == 201
            login1 = client.post(
                "/api/v1/auth/login",
                json={"email": "u1@documind.ai", "password": "Password123!"},
            )
            assert login1.status_code == 200
            token1 = login1.json()["access_token"]
            h1 = {"Authorization": f"Bearer {token1}"}
            client.cookies.clear()

            # 3. Dashboard initial load
            assert client.get("/api/v1/documents", headers=h1).json()["total"] == 0
            assert client.get("/api/v1/chat/sessions", headers=h1).json()["total"] == 0

            # 4-6. Upload PDF -> PyPDF extraction -> auto FAISS indexing
            pdf1 = _build_sample_pdf_bytes(
                [
                    "Neural feature extraction improved accuracy by 15 percent.",
                    "FAISS enables vector similarity retrieval.",
                ],
                title="Neural Report",
            )
            up1 = client.post(
                "/api/v1/documents/upload",
                files={"file": ("doc_one.pdf", pdf1, "application/pdf")},
                headers=h1,
            )
            assert up1.status_code == 201
            doc1 = up1.json()["document"]
            assert doc1["processing_status"] == "processed"
            assert doc1["embedding_status"] == "indexed"
            assert doc1["page_count"] == 2

            # 7-9. Create conversation, ask in AI Chat, get grounded answer & inline citation file
            sess_resp = client.post("/api/v1/chat/sessions", json={}, headers=h1)
            assert sess_resp.status_code == 201
            session_id = sess_resp.json()["id"]

            msg_resp = client.post(
                f"/api/v1/chat/sessions/{session_id}/messages",
                json={"question": "What improved accuracy?", "document_ids": [doc1["id"]]},
                headers=h1,
            )
            assert msg_resp.status_code == 200
            assert len(msg_resp.json()["citations"]) >= 1
            cited_doc = msg_resp.json()["citations"][0]["document_id"]
            file_stream = client.get(f"/api/v1/documents/{cited_doc}/file", headers=h1)
            assert file_stream.status_code == 200
            assert "inline" in file_stream.headers.get("content-disposition", "")

            # 10-12. Summary, Insights, Suggested Questions
            assert client.post(
                f"/api/v1/documents/{doc1['id']}/summary",
                json={"summary_type": "brief"},
                headers=h1,
            ).status_code == 200
            assert client.post(
                f"/api/v1/documents/{doc1['id']}/insights",
                json={},
                headers=h1,
            ).status_code == 200
            assert len(
                client.post(
                    f"/api/v1/documents/{doc1['id']}/suggested-questions",
                    json={},
                    headers=h1,
                ).json()["questions"]
            ) == 5

            # 13. Upload second PDF & compare two documents
            pdf2 = _build_sample_pdf_bytes(["MySQL and vector latency comparison report."])
            up2 = client.post(
                "/api/v1/documents/upload",
                files={"file": ("doc_two.pdf", pdf2, "application/pdf")},
                headers=h1,
            )
            doc2 = up2.json()["document"]
            cmp_resp = client.post(
                "/api/v1/documents/compare",
                json={
                    "document_ids": [doc1["id"], doc2["id"]],
                    "comparison_question": "Compare accuracy and latency",
                },
                headers=h1,
            )
            assert cmp_resp.status_code == 200
            assert len(cmp_resp.json()["similarities"]) == 1

            # 14-15. Rename conversation & verify pagination
            assert client.patch(
                f"/api/v1/chat/sessions/{session_id}",
                json={"title": "Neural Accuracy Study"},
                headers=h1,
            ).status_code == 200
            assert client.get("/api/v1/chat/sessions?limit=1&offset=0", headers=h1).json()["total"] == 1

            # 16. Log out & verify old token revoked
            assert client.post("/api/v1/auth/logout", headers=h1).status_code == 200
            assert client.get("/api/v1/auth/me", headers=h1).status_code == 401

            # 17-18. Log in again & verify persistence
            login1_again = client.post(
                "/api/v1/auth/login",
                json={"email": "u1@documind.ai", "password": "Password123!"},
            )
            h1_new = {"Authorization": f"Bearer {login1_again.json()['access_token']}"}
            client.cookies.clear()
            assert client.get("/api/v1/documents", headers=h1_new).json()["total"] == 2
            assert client.get(f"/api/v1/chat/sessions/{session_id}", headers=h1_new).json()["session"]["title"] == "Neural Accuracy Study"

            # 19-20. Register User 2 & verify total isolation
            assert client.post(
                "/api/v1/auth/register",
                json={"full_name": "User Two", "email": "u2@documind.ai", "password": "Password123!"},
            ).status_code == 201
            login2 = client.post(
                "/api/v1/auth/login",
                json={"email": "u2@documind.ai", "password": "Password123!"},
            )
            h2 = {"Authorization": f"Bearer {login2.json()['access_token']}"}
            client.cookies.clear()

            assert client.get("/api/v1/documents", headers=h2).json()["total"] == 0
            assert client.get("/api/v1/chat/sessions", headers=h2).json()["total"] == 0
            assert client.get(f"/api/v1/documents/{doc1['id']}", headers=h2).status_code == 404
            assert client.get(f"/api/v1/chat/sessions/{session_id}", headers=h2).status_code == 404
            assert client.post(
                "/api/v1/chat/ask",
                json={"question": "Steal", "document_ids": [doc1["id"]]},
                headers=h2,
            ).status_code == 404
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()
        reset_login_rate_limits()
