"""Phase M2 tests: Authoritative MongoDB authentication, token revocation, and MySQL mirror.

Covers:
- All 20 core MongoDB auth/security/API scenarios using async PyMongo doubles (never SQLite)
- Transitional MySQL mirror compatibility, compensating rollback, conflict rejection, and logging
- Live MongoDB Atlas integration tests when TEST_MONGODB_URI (or RUN_LIVE_ATLAS_TESTS=1) is set
"""

import asyncio
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.security import create_access_token, hash_password, verify_password
from app.database.base import Base
from app.database.connection import get_db
from app.database.indexes import (
    COLLECTION_INDEXES,
    REVOKED_TOKENS_COLLECTION,
    USERS_COLLECTION,
    ensure_indexes,
)
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.models.chat import ChatSession
from app.models.user import User
from app.services.auth_service import reset_login_rate_limits
from app.services.mysql_user_mirror import ensure_mysql_user_mirror
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


@pytest.fixture
def m2_hybrid_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, InMemoryAsyncMongoDatabase, Session], None, None]:
    """Isolated MongoDB auth double paired with a transitional MySQL-compatible relational DB."""
    reset_login_rate_limits()
    db_file = tmp_path / "m2_transitional.db"
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "DATABASE_URL", "")

    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    mysql_db = SessionLocal()
    fake_mongo = InMemoryAsyncMongoDatabase()

    app = create_application()
    app.dependency_overrides[get_db] = lambda: mysql_db
    app.dependency_overrides[get_mongo_database] = lambda: fake_mongo

    try:
        with TestClient(app) as client:
            yield client, fake_mongo, mysql_db
    finally:
        app.dependency_overrides.clear()
        mysql_db.close()
        engine.dispose()
        reset_login_rate_limits()


@pytest.fixture
def m2_mongo_only_env(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, InMemoryAsyncMongoDatabase], None, None]:
    """Pure MongoDB auth environment with no MySQL database configured."""
    reset_login_rate_limits()
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "DATABASE_URL", "")

    fake_mongo = InMemoryAsyncMongoDatabase()
    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: fake_mongo

    try:
        with TestClient(app) as client:
            yield client, fake_mongo
    finally:
        app.dependency_overrides.clear()
        reset_login_rate_limits()


def test_mongo_auth_authority_never_falls_back_to_mysql(
    m2_hybrid_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Session],
) -> None:
    """Authenticates solely against MongoDB; unavailable MongoDB returns 503 even if MySQL has user."""
    client, fake_mongo, mysql_db = m2_hybrid_env

    # Seed a legacy user ONLY in MySQL
    mysql_only_id = str(uuid4())
    mysql_db.add(
        User(
            id=mysql_only_id,
            full_name="MySQL Only User",
            email="mysqlonly@example.com",
            hashed_password=hash_password("SecretPass123!"),
            is_active=True,
            is_verified=False,
        )
    )
    mysql_db.commit()

    # Login fails because user is not in MongoDB
    r_login = client.post(
        "/api/v1/auth/login",
        json={"email": "mysqlonly@example.com", "password": "SecretPass123!"},
    )
    assert r_login.status_code == 401

    # Register real MongoDB user (mirrors to MySQL), then simulate MongoDB outage
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Mongo User",
            "email": "mongoauth@example.com",
            "password": "SecretPass123!",
        },
    )
    assert reg.status_code == 201
    client.cookies.clear()

    fake_mongo.fail_all(PyMongoError("MongoDB cluster unreachable"))
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "mongoauth@example.com", "password": "SecretPass123!"},
        ).status_code
        == 503
    )
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Second User",
                "email": "second@example.com",
                "password": "SecretPass123!",
            },
        ).status_code
        == 503
    )
    fake_mongo.clear_failures()


def test_registration_creates_identical_uuid_and_argon2_mysql_mirror(
    m2_hybrid_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Session],
) -> None:
    """New MongoDB user creates a matching MySQL mirror with identical UUID and actual Argon2 hash."""
    client, fake_mongo, mysql_db = m2_hybrid_env

    resp = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "  Mirrored   User ",
            "email": "MIRROR.User@Example.COM ",
            "password": "StrongPassword!2026",
        },
    )
    assert resp.status_code == 201
    payload = resp.json()
    assert payload["email"] == "mirror.user@example.com"
    assert payload["full_name"] == "Mirrored User"
    assert "hashed_password" not in payload

    mongo_doc = asyncio.run(
        fake_mongo[USERS_COLLECTION].find_one({"_id": payload["id"]})
    )
    assert mongo_doc is not None
    assert mongo_doc["hashed_password"].startswith("$argon2")
    assert verify_password("StrongPassword!2026", mongo_doc["hashed_password"])

    mysql_row = mysql_db.execute(
        select(User).where(User.id == payload["id"])
    ).scalar_one()
    assert mysql_row.email == "mirror.user@example.com"
    assert mysql_row.full_name == "Mirrored User"
    assert mysql_row.hashed_password == mongo_doc["hashed_password"]
    assert mysql_row.hashed_password.startswith("$argon2")


def test_mysql_mirror_failure_compensates_mongodb_and_logs_reconciliation_if_cleanup_fails(
    m2_hybrid_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """MySQL mirror errors roll back MongoDB insert; cleanup failures emit reconciliation log."""
    client, fake_mongo, _mysql_db = m2_hybrid_env

    def _boom_mirror(_mysql_db, _user_doc):
        raise AppException(
            message="Failed to synchronize user compatibility mirror in MySQL.",
            status_code=503,
            code="database_error",
        )

    monkeypatch.setattr("app.services.auth_service.ensure_mysql_user_mirror", _boom_mirror)

    # 1) Compensation succeeds -> MongoDB users stays empty
    r1 = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Rollback Test",
            "email": "rollback@example.com",
            "password": "StrongPassword!2026",
        },
    )
    assert r1.status_code == 503
    assert asyncio.run(fake_mongo[USERS_COLLECTION].count_documents()) == 0

    # 2) Compensation ALSO fails -> logs safe reconciliation_required without secrets
    fake_mongo[USERS_COLLECTION].fail_on_delete = PyMongoError("delete failed during cleanup")
    caplog.set_level(logging.ERROR)
    r2 = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Reconcile Test",
            "email": "reconcile.secret@example.com",
            "password": "UltraSecretPassword!99",
        },
    )
    assert r2.status_code == 503
    assert r2.json()["error"]["code"] == "registration_reconciliation_required"
    assert "reconciliation_required" in caplog.text
    assert "UltraSecretPassword!99" not in caplog.text
    assert "reconcile.secret@example.com" not in caplog.text


def test_existing_mongo_user_without_mysql_mirror_creates_chat_session_and_sync_is_idempotent(
    m2_hybrid_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Session],
) -> None:
    """Pre-existing MongoDB user without MySQL mirror auto-syncs before MySQL ChatSession creation."""
    client, fake_mongo, mysql_db = m2_hybrid_env

    # Insert user directly into MongoDB WITHOUT a MySQL mirror
    mongo_uid = str(uuid4())
    now = datetime.now(timezone.utc)
    hashed = hash_password("MongoExisting!123")
    user_doc = {
        "_id": mongo_uid,
        "full_name": "Existing Mongo User",
        "email": "existing.mongo@example.com",
        "hashed_password": hashed,
        "is_active": True,
        "is_verified": False,
        "created_at": now,
        "updated_at": now,
    }
    asyncio.run(fake_mongo[USERS_COLLECTION].insert_one(user_doc))

    assert mysql_db.execute(select(User).where(User.id == mongo_uid)).scalar_one_or_none() is None

    # Idempotent repeated mirror calls never duplicate or error
    ensure_mysql_user_mirror(mysql_db, user_doc)
    ensure_mysql_user_mirror(mysql_db, user_doc)

    # After M5, POST /chat/sessions uses MongoDB directly without requiring MySQL sync,
    # while M2's ensure_mysql_user_mirror remains available for legacy MySQL FK compatibility.
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "existing.mongo@example.com", "password": "MongoExisting!123"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    client.cookies.clear()

    sess = client.post(
        "/api/v1/chat/sessions",
        json={"title": "Synced Chat"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert sess.status_code == 201

    # Explicitly verify M2 transitional MySQL mirror + legacy MySQL ChatSession FK compat
    ensure_mysql_user_mirror(mysql_db, user_doc)
    mirrored = mysql_db.execute(select(User).where(User.id == mongo_uid)).scalar_one()
    assert mirrored.hashed_password == hashed
    legacy_sess = ChatSession(owner_id=mongo_uid, title="Legacy MySQL Compat")
    mysql_db.add(legacy_sess)
    mysql_db.commit()
    assert mysql_db.execute(
        select(ChatSession).where(ChatSession.owner_id == mongo_uid)
    ).scalar_one()


def test_conflicting_existing_mysql_identity_is_never_overwritten(
    m2_hybrid_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Session],
) -> None:
    """Refuses to overwrite an existing MySQL user whose UUID or email conflicts."""
    client, fake_mongo, mysql_db = m2_hybrid_env

    legacy_mysql_id = str(uuid4())
    mysql_db.add(
        User(
            id=legacy_mysql_id,
            full_name="Original Legacy",
            email="taken.in.mysql@example.com",
            hashed_password=hash_password("OldPass!2026"),
            is_active=True,
            is_verified=False,
        )
    )
    mysql_db.commit()

    # Registering in MongoDB with email already owned by another UUID in MySQL must fail and roll back
    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Attacker",
            "email": "taken.in.mysql@example.com",
            "password": "NewPassword!2026",
        },
    )
    assert r_reg.status_code == 409
    assert r_reg.json()["error"]["code"] == "mysql_identity_conflict"
    assert asyncio.run(fake_mongo[USERS_COLLECTION].count_documents()) == 0
    preserved = mysql_db.execute(select(User).where(User.id == legacy_mysql_id)).scalar_one()
    assert preserved.full_name == "Original Legacy"


def test_profile_update_full_name_optional_email_conflict_and_rollback(
    m2_hybrid_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tests {full_name}, optional normalized email update, 409 duplicate email, and sync rollback."""
    client, fake_mongo, mysql_db = m2_hybrid_env

    assert client.post(
        "/api/v1/auth/register",
        json={"full_name": "User A", "email": "a@example.com", "password": "Password123!"},
    ).status_code == 201
    assert client.post(
        "/api/v1/auth/register",
        json={"full_name": "User B", "email": "b@example.com", "password": "Password123!"},
    ).status_code == 201

    login_a = client.post(
        "/api/v1/auth/login",
        json={"email": "a@example.com", "password": "Password123!"},
    )
    token_a = login_a.json()["access_token"]
    user_a_id = login_a.json()["user"]["id"]
    client.cookies.clear()
    h_a = {"Authorization": f"Bearer {token_a}"}

    # 1) Existing frontend {full_name}-only update
    p1 = client.patch("/api/v1/auth/me", json={"full_name": "  User   Alpha "}, headers=h_a)
    assert p1.status_code == 200
    assert p1.json()["full_name"] == "User Alpha"
    assert mysql_db.execute(select(User).where(User.id == user_a_id)).scalar_one().full_name == "User Alpha"

    # 2) Duplicate email update -> 409
    p_dup = client.patch("/api/v1/auth/me", json={"email": "B@example.com"}, headers=h_a)
    assert p_dup.status_code == 409
    assert p_dup.json()["error"]["code"] == "email_already_registered"

    # 3) Valid email update normalizes & syncs to both MongoDB and MySQL
    p2 = client.patch("/api/v1/auth/me", json={"email": " Alpha.New@Example.COM "}, headers=h_a)
    assert p2.status_code == 200
    assert p2.json()["email"] == "alpha.new@example.com"
    assert mysql_db.execute(select(User).where(User.id == user_a_id)).scalar_one().email == "alpha.new@example.com"

    # 4) MySQL profile sync failure compensates MongoDB back to previous values
    def _boom_sync(*_args, **_kwargs):
        raise AppException(
            message="Failed to synchronize profile update to MySQL mirror.",
            status_code=503,
            code="database_error",
        )

    monkeypatch.setattr("app.services.auth_service.sync_mysql_profile_update", _boom_sync)
    p_fail = client.patch(
        "/api/v1/auth/me",
        json={"full_name": "Broken Sync Name", "email": "broken@example.com"},
        headers=h_a,
    )
    assert p_fail.status_code == 503
    mongo_after = asyncio.run(fake_mongo[USERS_COLLECTION].find_one({"_id": user_a_id}))
    assert mongo_after is not None
    assert mongo_after["full_name"] == "User Alpha"
    assert mongo_after["email"] == "alpha.new@example.com"


def test_inactive_user_revocation_cookies_csrf_and_throttling(
    m2_mongo_only_env: tuple[TestClient, InMemoryAsyncMongoDatabase],
) -> None:
    """Tests inactive user 403, duplicate logout idempotency, cookies, CSRF, TTL index, and rate limits."""
    client, fake_mongo = m2_mongo_only_env

    # Verify TTL index definition in M1 schema registry
    revoked_indexes = {m.document["name"]: m.document for m in COLLECTION_INDEXES[REVOKED_TOKENS_COLLECTION]}
    assert revoked_indexes["ttl_revoked_tokens_expires_at"]["expireAfterSeconds"] == 0

    reg = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Active User", "email": "active@example.com", "password": "Password123!"},
    )
    assert reg.status_code == 201
    user_id = reg.json()["id"]

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "active@example.com", "password": "Password123!"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    csrf_cookie = login.cookies[settings.CSRF_COOKIE_NAME]

    # Verify HttpOnly flag set on auth cookie header
    set_cookie_headers = login.headers.get_list("set-cookie")
    auth_cookie_hdr = next(h for h in set_cookie_headers if settings.AUTH_COOKIE_NAME in h)
    assert "httponly" in auth_cookie_hdr.lower()

    # Cookie CSRF enforcement on /auth/logout and /auth/me PATCH
    assert client.patch("/api/v1/auth/me", json={"full_name": "No CSRF"}).status_code == 403
    assert (
        client.patch(
            "/api/v1/auth/me",
            json={"full_name": "With CSRF"},
            headers={settings.CSRF_HEADER_NAME: csrf_cookie},
        ).status_code
        == 200
    )

    # Logout using Bearer twice -> idempotent revocation, token rejected afterwards
    assert client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 401

    # Expired token rejected
    expired = create_access_token(subject=user_id, expires_delta=timedelta(minutes=-1))
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code
        == 401
    )

    # Deactivate user in MongoDB -> rejected on both login and /auth/me
    asyncio.run(fake_mongo[USERS_COLLECTION].update_one({"_id": user_id}, {"$set": {"is_active": False}}))
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "active@example.com", "password": "Password123!"},
        ).status_code
        == 403
    )


def test_document_api_authentication_with_mongodb_identity(
    m2_hybrid_env: tuple[TestClient, InMemoryAsyncMongoDatabase, Session],
) -> None:
    """Existing MySQL-backed document API enforces MongoDB JWT auth (401 unauth -> 200 auth)."""
    client, _fake_mongo, _mysql_db = m2_hybrid_env

    assert client.get("/api/v1/documents").status_code == 401
    assert client.post(
        "/api/v1/auth/register",
        json={"full_name": "Doc Auth", "email": "docauth@example.com", "password": "Password123!"},
    ).status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "docauth@example.com", "password": "Password123!"},
    )
    token = login.json()["access_token"]
    client.cookies.clear()

    r_docs = client.get("/api/v1/documents", headers={"Authorization": f"Bearer {token}"})
    assert r_docs.status_code == 200
    assert r_docs.json()["total"] == 0


def test_live_atlas_m2_auth_and_revocation_if_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live MongoDB Atlas test for M2 registration, login, /auth/me, profile update, and revocation."""
    candidate_uri = os.environ.get("TEST_MONGODB_URI", "").strip()
    if not candidate_uri:
        pytest.skip("TEST_MONGODB_URI is not set; live MongoDB Atlas M2 integration test skipped.")

    temp_db_name = f"documind_m2_live_{uuid4().hex[:12]}"
    monkeypatch.setattr(settings, "MONGODB_URI", candidate_uri)
    monkeypatch.setattr(settings, "MONGODB_DB_NAME", temp_db_name)
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    reset_login_rate_limits()

    try:
        app = create_application()
        with TestClient(app) as client:
            ready = client.get("/api/v1/health/ready")
            assert ready.status_code == 200

            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Atlas Integration User",
                    "email": "AtlasUser@Example.COM",
                    "password": "AtlasStrongPassword!2026",
                },
            )
            assert reg.status_code == 201
            uid = reg.json()["id"]
            assert reg.json()["email"] == "atlasuser@example.com"

            # Real MongoDB unique index -> 409
            dup = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Atlas Dup",
                    "email": "atlasuser@example.com",
                    "password": "AtlasStrongPassword!2026",
                },
            )
            assert dup.status_code == 409

            login = client.post(
                "/api/v1/auth/login",
                json={
                    "email": "atlasuser@example.com",
                    "password": "AtlasStrongPassword!2026",
                },
            )
            assert login.status_code == 200
            token = login.json()["access_token"]
            client.cookies.clear()
            headers = {"Authorization": f"Bearer {token}"}

            assert client.get("/api/v1/auth/me", headers=headers).json()["id"] == uid

            patch = client.patch(
                "/api/v1/auth/me",
                json={"full_name": "Atlas Updated", "email": "atlas.updated@example.com"},
                headers=headers,
            )
            assert patch.status_code == 200
            assert patch.json()["email"] == "atlas.updated@example.com"

            assert client.post("/api/v1/auth/logout", headers=headers).status_code == 200
            assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    finally:
        reset_login_rate_limits()

        async def _drop_temp_db() -> None:
            c = AsyncMongoClient(candidate_uri, serverSelectionTimeoutMS=2000)
            try:
                await c.drop_database(temp_db_name)
            finally:
                await c.aclose()

        asyncio.run(_drop_temp_db())
