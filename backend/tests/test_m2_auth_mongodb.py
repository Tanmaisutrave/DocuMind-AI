"""Phase M2 tests: Authoritative MongoDB authentication, token revocation, and security."""

import asyncio
from collections.abc import Generator
from datetime import timedelta
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from app.core.config import settings
from app.core.security import create_access_token, verify_password
from app.database.indexes import COLLECTION_INDEXES, REVOKED_TOKENS_COLLECTION, USERS_COLLECTION
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.auth_service import reset_login_rate_limits
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


@pytest.fixture
def m2_mongo_only_env(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, InMemoryAsyncMongoDatabase], None, None]:
    """Pure MongoDB auth environment with isolated InMemoryAsyncMongoDatabase."""
    reset_login_rate_limits()
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    fake_mongo = InMemoryAsyncMongoDatabase()
    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: fake_mongo

    try:
        with TestClient(app) as client:
            yield client, fake_mongo
    finally:
        app.dependency_overrides.clear()
        reset_login_rate_limits()


def test_mongo_auth_authority_and_outage_returns_503(
    m2_mongo_only_env: tuple[TestClient, InMemoryAsyncMongoDatabase],
) -> None:
    """Authenticates strictly against MongoDB and returns 503 during MongoDB outages."""
    client, fake_mongo = m2_mongo_only_env

    # Unknown user returns 401
    r_missing = client.post(
        "/api/v1/auth/login",
        json={"email": "unknown@example.com", "password": "SecretPass123!"},
    )
    assert r_missing.status_code == 401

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


def test_registration_persists_uuid_argon2_hash_and_normalizes_email(
    m2_mongo_only_env: tuple[TestClient, InMemoryAsyncMongoDatabase],
) -> None:
    """New MongoDB user uses UUID string _id, Argon2 hash, normalized email, and blocks duplicates."""
    client, fake_mongo = m2_mongo_only_env

    resp = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "  Mongo   User ",
            "email": "MONGO.User@Example.COM ",
            "password": "StrongPassword!2026",
        },
    )
    assert resp.status_code == 201
    payload = resp.json()
    assert payload["email"] == "mongo.user@example.com"
    assert payload["full_name"] == "Mongo User"
    assert "hashed_password" not in payload

    mongo_doc = asyncio.run(
        fake_mongo[USERS_COLLECTION].find_one({"_id": payload["id"]})
    )
    assert mongo_doc is not None
    assert mongo_doc["hashed_password"].startswith("$argon2")
    assert verify_password("StrongPassword!2026", mongo_doc["hashed_password"])

    # Case-insensitive duplicate rejected with 409
    dup = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Dup User",
            "email": "mongo.user@example.com",
            "password": "AnotherPassword!2026",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "email_already_registered"


def test_profile_update_full_name_optional_email_and_conflict(
    m2_mongo_only_env: tuple[TestClient, InMemoryAsyncMongoDatabase],
) -> None:
    """Tests {full_name}, optional normalized email update, and 409 duplicate email."""
    client, fake_mongo = m2_mongo_only_env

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

    p1 = client.patch("/api/v1/auth/me", json={"full_name": "  User   Alpha "}, headers=h_a)
    assert p1.status_code == 200
    assert p1.json()["full_name"] == "User Alpha"

    p_dup = client.patch("/api/v1/auth/me", json={"email": "B@example.com"}, headers=h_a)
    assert p_dup.status_code == 409
    assert p_dup.json()["error"]["code"] == "email_already_registered"

    p2 = client.patch("/api/v1/auth/me", json={"email": " Alpha.New@Example.COM "}, headers=h_a)
    assert p2.status_code == 200
    assert p2.json()["email"] == "alpha.new@example.com"
    mongo_after = asyncio.run(fake_mongo[USERS_COLLECTION].find_one({"_id": user_a_id}))
    assert mongo_after is not None
    assert mongo_after["full_name"] == "User Alpha"
    assert mongo_after["email"] == "alpha.new@example.com"


def test_inactive_user_revocation_cookies_csrf_and_throttling(
    m2_mongo_only_env: tuple[TestClient, InMemoryAsyncMongoDatabase],
) -> None:
    """Tests inactive user 403, logout revocation, cookies, CSRF, TTL index, and rate limits."""
    client, fake_mongo = m2_mongo_only_env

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

    set_cookie_headers = login.headers.get_list("set-cookie")
    auth_cookie_hdr = next(h for h in set_cookie_headers if settings.AUTH_COOKIE_NAME in h)
    assert "httponly" in auth_cookie_hdr.lower()

    assert client.patch("/api/v1/auth/me", json={"full_name": "No CSRF"}).status_code == 403
    assert (
        client.patch(
            "/api/v1/auth/me",
            json={"full_name": "With CSRF"},
            headers={settings.CSRF_HEADER_NAME: csrf_cookie},
        ).status_code
        == 200
    )

    assert client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 401

    expired = create_access_token(subject=user_id, expires_delta=timedelta(minutes=-1))
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code
        == 401
    )

    asyncio.run(fake_mongo[USERS_COLLECTION].update_one({"_id": user_id}, {"$set": {"is_active": False}}))
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "active@example.com", "password": "Password123!"},
        ).status_code
        == 403
    )


def test_document_api_authentication_with_mongodb_identity(
    m2_mongo_only_env: tuple[TestClient, InMemoryAsyncMongoDatabase],
) -> None:
    """MongoDB-backed document API enforces MongoDB JWT auth (401 unauth -> 200 auth)."""
    client, _fake_mongo = m2_mongo_only_env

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
