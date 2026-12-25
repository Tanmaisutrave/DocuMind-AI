"""Automated tests for Phase 9: User Auth, JWT/Cookie Security, Ownership Isolation, and Chat History."""

import asyncio
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.endpoints.chat import get_rag_service
from app.core.config import settings
from app.core.security import create_access_token
from app.database.base import Base
from app.database.connection import get_db
from app.database.indexes import (
    CHAT_MESSAGES_COLLECTION,
    CHAT_SESSIONS_COLLECTION,
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENTS_COLLECTION,
    REVOKED_TOKENS_COLLECTION,
    USERS_COLLECTION,
)
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.models.user import User
from app.services.auth_service import reset_login_rate_limits
from app.services.embedding_service import EmbeddingService
from app.services.indexing_service import index_document
from app.services.rag_service import RagService
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


class DeterministicAuthEmbedder:
    """Deterministic keyword-projection embedder for authenticated RAG tests."""

    KEYWORDS = ("neural", "accuracy", "faiss", "mysql", "privacy", "security")

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [float(lowered.count(k)) for k in self.KEYWORDS]
        vec.append(0.05)
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class MockAuthChatClient:
    """Deterministic Gemini chat double."""

    def __init__(self, chunk_id_provider) -> None:
        self.chunk_id_provider = chunk_id_provider

    def invoke(self, _messages) -> AIMessage:
        chunk_ids = self.chunk_id_provider()
        return AIMessage(
            content=json.dumps(
                {
                    "answer": "Authenticated RAG answer grounded in the user's PDF.",
                    "cited_chunk_ids": chunk_ids,
                    "insufficient_context": False,
                }
            )
        )


@pytest.fixture
def auth_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, Session, Path, Path], None, None]:
    """Provide an isolated DB, persistent storage, and FastAPI TestClient without auth bypass."""
    reset_login_rate_limits()
    db_file = tmp_path / "test_auth_chat.db"
    upload_dir = tmp_path / "uploads"
    faiss_dir = tmp_path / "faiss"
    upload_dir.mkdir(parents=True, exist_ok=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "FAISS_DIR", str(faiss_dir))
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setattr(settings, "GEMINI_CHAT_MODEL", "gemini-3.6-flash")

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

    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=DeterministicAuthEmbedder(),
        query_client=DeterministicAuthEmbedder(),
    )

    fake_mongo = InMemoryAsyncMongoDatabase()
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    def _latest_chunk_ids() -> list[int]:
        return [
            int(doc["faiss_id"])
            for doc in fake_mongo[DOCUMENT_CHUNKS_COLLECTION].docs
            if "faiss_id" in doc
        ]

    rag = RagService(
        chat_model_name="gemini-3.6-flash",
        similarity_threshold=0.1,
        embedding_service=embedder,
        chat_client=MockAuthChatClient(_latest_chunk_ids),
    )

    app = create_application()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_mongo_database] = lambda: fake_mongo
    app.dependency_overrides[get_rag_service] = lambda: rag

    with TestClient(app) as client:
        yield client, db, upload_dir, faiss_dir, fake_mongo

    app.dependency_overrides.clear()
    db.close()
    engine.dispose()
    reset_login_rate_limits()


def _register_and_login(
    client: TestClient,
    full_name: str,
    email: str,
    password: str = "StrongPass!2026",
) -> tuple[dict, str]:
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"full_name": full_name, "email": email, "password": password},
    )
    assert reg_resp.status_code == 201
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200
    data = login_resp.json()
    return data["user"], data["access_token"]


def _seed_user_indexed_doc(
    fake_mongo: InMemoryAsyncMongoDatabase,
    upload_dir: Path,
    owner_id: str,
    doc_id: str,
    filename: str,
    page_num: int,
    text: str,
) -> str:
    stored = f"{doc_id}.pdf"
    (upload_dir / stored).write_bytes(b"%PDF-1.4\n%test")
    now = datetime.now(timezone.utc)
    asyncio.run(
        fake_mongo[DOCUMENTS_COLLECTION].insert_one(
            {
                "_id": doc_id,
                "owner_id": owner_id,
                "original_filename": filename,
                "stored_filename": stored,
                "file_path": stored,
                "mime_type": "application/pdf",
                "file_size": 256,
                "page_count": 1,
                "extracted_char_count": len(text),
                "processing_status": "processed",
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
        fake_mongo[DOCUMENT_PAGES_COLLECTION].insert_one(
            {
                "_id": str(uuid4()),
                "document_id": doc_id,
                "owner_id": owner_id,
                "page_number": page_num,
                "content": text,
                "char_count": len(text),
                "created_at": now,
            }
        )
    )

    embedder = EmbeddingService(
        model_name="gemini-embedding-001",
        document_client=DeterministicAuthEmbedder(),
        query_client=DeterministicAuthEmbedder(),
    )
    asyncio.run(index_document(fake_mongo, doc_id, owner_id=owner_id, embedding_service=embedder))
    return doc_id


def test_registration_duplicate_email_hashing_and_login(
    auth_env: tuple[TestClient, Session, Path, Path, InMemoryAsyncMongoDatabase],
) -> None:
    """Tests registration, Argon2 password hashing, duplicate rejection, and login errors."""
    client, db, _, _, fake_mongo = auth_env

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "  Alice   Smith ",
            "email": "Alice.Smith@Example.COM ",
            "password": "MySecurePassword123!",
        },
    )
    assert reg.status_code == 201
    user_data = reg.json()
    assert user_data["email"] == "alice.smith@example.com"
    assert user_data["full_name"] == "Alice Smith"
    assert "hashed_password" not in user_data
    assert "password" not in user_data

    import asyncio

    mongo_user = asyncio.run(
        fake_mongo[USERS_COLLECTION].find_one({"email": "alice.smith@example.com"})
    )
    assert mongo_user is not None
    assert mongo_user["hashed_password"] != "MySecurePassword123!"
    assert mongo_user["hashed_password"].startswith("$argon2")

    db_user = db.execute(select(User).where(User.email == "alice.smith@example.com")).scalar_one()
    assert db_user.id == mongo_user["_id"]
    assert db_user.hashed_password == mongo_user["hashed_password"]

    # Duplicate email (case-insensitive) -> 409
    dup = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Alice Duplicate",
            "email": "alice.smith@example.com",
            "password": "AnotherPassword123!",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "email_already_registered"

    # Incorrect password -> 401
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice.smith@example.com", "password": "WrongPassword"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error"]["code"] == "invalid_credentials"

    # Valid login sets HttpOnly cookie, CSRF cookie, and returns bearer token
    ok_login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice.smith@example.com", "password": "MySecurePassword123!"},
    )
    assert ok_login.status_code == 200
    login_json = ok_login.json()
    assert login_json["token_type"] == "bearer"
    assert login_json["user"]["id"] == user_data["id"]
    assert settings.AUTH_COOKIE_NAME in ok_login.cookies
    assert settings.CSRF_COOKIE_NAME in ok_login.cookies


def test_jwt_validation_expiration_logout_revocation_and_csrf(
    auth_env: tuple[TestClient, Session, Path, Path, InMemoryAsyncMongoDatabase],
) -> None:
    """Rejects unauthenticated, invalid, expired, and logged-out tokens; enforces CSRF on cookies."""
    client, _db, _, _, fake_mongo = auth_env
    user, token = _register_and_login(client, "Bob Tester", "bob@example.com")

    # Protected endpoints fail when unauthenticated (clear cookies from login response first)
    client.cookies.clear()
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/documents").status_code == 401
    assert client.get("/api/v1/chat/sessions").status_code == 401
    assert client.post("/api/v1/chat/ask", json={"question": "hi", "document_ids": ["x"]}).status_code == 401

    # Invalid JWT -> 401
    assert client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    ).status_code == 401

    # Expired JWT -> 401 token_expired
    expired_token = create_access_token(
        subject=user["id"],
        expires_delta=timedelta(minutes=-5),
    )
    r_exp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert r_exp.status_code == 401
    assert r_exp.json()["error"]["code"] == "token_expired"

    # Valid Bearer token accesses /auth/me
    r_me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_me.status_code == 200
    assert r_me.json()["email"] == "bob@example.com"

    # Logout revokes jti in MongoDB so the token cannot be reused
    r_logout = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert r_logout.status_code == 200
    assert len(fake_mongo[REVOKED_TOKENS_COLLECTION].docs) == 1

    r_reused = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_reused.status_code == 401
    assert r_reused.json()["error"]["code"] == "token_revoked"

    # Cookie auth requires CSRF header on mutating requests
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.com", "password": "StrongPass!2026"},
    )
    csrf_val = login_resp.cookies[settings.CSRF_COOKIE_NAME]
    r_no_csrf = client.post("/api/v1/chat/sessions", json={"title": "No CSRF"})
    assert r_no_csrf.status_code == 403
    assert r_no_csrf.json()["error"]["code"] == "csrf_validation_failed"

    r_with_csrf = client.post(
        "/api/v1/chat/sessions",
        json={"title": "With CSRF"},
        headers={settings.CSRF_HEADER_NAME: csrf_val},
    )
    assert r_with_csrf.status_code == 201


def test_cross_user_isolation_and_authenticated_rag_and_chat_history(
    auth_env: tuple[TestClient, Session, Path, Path, InMemoryAsyncMongoDatabase],
) -> None:
    """Enforces user isolation across documents, FAISS, RAG, and persistent chat history."""
    client, _db, upload_dir, faiss_dir, fake_mongo = auth_env
    alice, alice_token = _register_and_login(client, "Alice Owner", "alice@domain.com")
    client.cookies.clear()
    bob, bob_token = _register_and_login(client, "Bob Other", "bob@domain.com")
    client.cookies.clear()

    alice_headers = {"Authorization": f"Bearer {alice_token}"}
    bob_headers = {"Authorization": f"Bearer {bob_token}"}

    alice_doc_id = _seed_user_indexed_doc(
        fake_mongo,
        upload_dir,
        owner_id=alice["id"],
        doc_id="99991111-1111-1111-1111-111111111111",
        filename="alice_notes.pdf",
        page_num=3,
        text="Neural accuracy and FAISS security protect Alice's documents.",
    )
    assert (faiss_dir / alice["id"] / "index.faiss").is_file()

    # Bob cannot list, read, stream, delete, or RAG-query Alice's document
    assert client.get("/api/v1/documents", headers=bob_headers).json()["total"] == 0
    assert client.get(f"/api/v1/documents/{alice_doc_id}", headers=bob_headers).status_code == 404
    assert client.get(f"/api/v1/documents/{alice_doc_id}/file", headers=bob_headers).status_code == 404
    assert client.delete(f"/api/v1/documents/{alice_doc_id}", headers=bob_headers).status_code == 404
    assert client.post(
        "/api/v1/chat/ask",
        json={"question": "What is in Alice's notes?", "document_ids": [alice_doc_id]},
        headers=bob_headers,
    ).status_code == 404

    # Alice can run /chat/ask directly with her authenticated identity
    r_ask = client.post(
        "/api/v1/chat/ask",
        json={"question": "How does FAISS security help?", "document_ids": [alice_doc_id]},
        headers=alice_headers,
    )
    assert r_ask.status_code == 200
    assert r_ask.json()["citations"][0]["document_id"] == alice_doc_id
    assert r_ask.json()["citations"][0]["page_number"] == 3

    # Alice creates a persistent chat session and sends a message
    r_create = client.post("/api/v1/chat/sessions", json={}, headers=alice_headers)
    assert r_create.status_code == 201
    session_id = r_create.json()["id"]
    assert r_create.json()["title"] == "New Conversation"

    r_msg = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={
            "question": "What improves neural accuracy in Alice's notes?",
            "document_ids": [alice_doc_id],
        },
        headers=alice_headers,
    )
    assert r_msg.status_code == 200
    msg_data = r_msg.json()
    assert msg_data["session"]["title"].startswith("What improves neural accuracy")
    assert msg_data["user_message"]["role"] == "user"
    assert msg_data["assistant_message"]["role"] == "assistant"
    assert msg_data["assistant_message"]["citations"][0]["page_number"] == 3

    # Bob cannot read, rename, message, or delete Alice's chat session
    assert client.get("/api/v1/chat/sessions", headers=bob_headers).json()["total"] == 0
    assert client.get(f"/api/v1/chat/sessions/{session_id}", headers=bob_headers).status_code == 404
    assert client.patch(
        f"/api/v1/chat/sessions/{session_id}",
        json={"title": "Hijacked"},
        headers=bob_headers,
    ).status_code == 404
    assert client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"question": "Steal", "ask_all": True},
        headers=bob_headers,
    ).status_code == 404
    assert client.delete(f"/api/v1/chat/sessions/{session_id}", headers=bob_headers).status_code == 404

    # Reloading Alice's session returns persisted messages and citations
    r_detail = client.get(f"/api/v1/chat/sessions/{session_id}", headers=alice_headers)
    assert r_detail.status_code == 200
    detail = r_detail.json()
    assert detail["session"]["message_count"] == 2
    assert len(detail["messages"]) == 2
    assert detail["messages"][1]["citations"][0]["original_filename"] == "alice_notes.pdf"
    assert detail["messages"][1]["citations"][0]["page_number"] == 3

    # Rename conversation
    r_rename = client.patch(
        f"/api/v1/chat/sessions/{session_id}",
        json={"title": "Alice Security Research"},
        headers=alice_headers,
    )
    assert r_rename.status_code == 200
    assert r_rename.json()["title"] == "Alice Security Research"

    # List sessions ordered by updated_at descending
    r_list = client.get("/api/v1/chat/sessions", headers=alice_headers)
    assert r_list.status_code == 200
    assert r_list.json()["total"] == 1
    assert r_list.json()["items"][0]["title"] == "Alice Security Research"

    # Delete session cascades to ChatMessage documents in MongoDB
    r_del = client.delete(f"/api/v1/chat/sessions/{session_id}", headers=alice_headers)
    assert r_del.status_code == 200
    assert asyncio.run(fake_mongo[CHAT_SESSIONS_COLLECTION].find_one({"_id": session_id})) is None
    assert (
        asyncio.run(fake_mongo[CHAT_MESSAGES_COLLECTION].count_documents({"session_id": session_id}))
        == 0
    )
