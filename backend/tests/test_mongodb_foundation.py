"""M1 tests: MongoDB config, AsyncMongoClient lifecycle, indexes, readiness, and error handling.

Separates deterministic unit tests (using AsyncMongoClient protocol doubles—never SQLite)
from live MongoDB integration tests (executed only when a real MongoDB instance is reachable).
"""

import asyncio
from datetime import datetime, timezone
import logging
import os
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI, status
from fastapi.testclient import TestClient
import pytest
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import (
    AutoReconnect,
    ConfigurationError as PyMongoConfigurationError,
    ConnectionFailure,
    DuplicateKeyError,
    NetworkTimeout,
    OperationFailure,
    PyMongoError,
    ServerSelectionTimeoutError,
)

from app.core.config import Settings, settings
from app.core.exceptions import AppException, ConfigurationError, register_exception_handlers
from app.database.indexes import (
    CHAT_MESSAGES_COLLECTION,
    CHAT_SESSIONS_COLLECTION,
    COLLECTION_INDEXES,
    COUNTERS_COLLECTION,
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENT_INSIGHTS_COLLECTION,
    DOCUMENT_PAGES_COLLECTION,
    DOCUMENT_SUMMARIES_COLLECTION,
    DOCUMENTS_COLLECTION,
    REVOKED_TOKENS_COLLECTION,
    SUGGESTED_QUESTIONS_COLLECTION,
    USERS_COLLECTION,
    ensure_indexes,
)
from app.database.mongo import (
    MongoLifecycleManager,
    create_async_mongo_client,
    get_mongo_database,
    shutdown_mongo,
    startup_mongo,
)
from app.main import create_application


class FakeAsyncCollection:
    """In-memory double simulating pymongo AsyncCollection.create_indexes."""

    def __init__(self, name: str, should_fail: bool = False) -> None:
        self.name = name
        self.should_fail = should_fail
        self.index_calls: list[list] = []
        self.registered_names: list[str] = []

    async def create_indexes(self, models, **_kwargs) -> list[str]:
        if self.should_fail:
            raise OperationFailure("Simulated index build failure")
        self.index_calls.append(list(models))
        names = [m.document["name"] for m in models]
        for name in names:
            if name not in self.registered_names:
                self.registered_names.append(name)
        return names


class FakeAdminDatabase:
    """Double for AsyncMongoClient.admin supporting ping and latency/timeout scenarios."""

    def __init__(self) -> None:
        self.reachable: bool = True
        self.delay_seconds: float = 0.0
        self.ping_count: int = 0

    async def command(self, cmd: str):
        assert cmd == "ping"
        self.ping_count += 1
        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)
        if not self.reachable:
            raise PyMongoError("Simulated unreachable MongoDB")
        return {"ok": 1.0}


class FakeAsyncDatabase:
    """Double for AsyncDatabase tracking per-collection create_indexes calls."""

    def __init__(self, failing_collection: str | None = None) -> None:
        self.collections: dict[str, FakeAsyncCollection] = {}
        self.failing_collection = failing_collection

    def __getitem__(self, name: str) -> FakeAsyncCollection:
        if name not in self.collections:
            self.collections[name] = FakeAsyncCollection(
                name,
                should_fail=(name == self.failing_collection),
            )
        return self.collections[name]


class FakeAsyncMongoClient:
    """Double for AsyncMongoClient verifying lifecycle, single-instance reuse, and aclose."""

    def __init__(self, db: FakeAsyncDatabase | None = None) -> None:
        self.admin = FakeAdminDatabase()
        self.db = db or FakeAsyncDatabase()
        self.closed: bool = False

    def __getitem__(self, _name: str) -> FakeAsyncDatabase:
        return self.db

    async def aclose(self) -> None:
        self.closed = True


# ---------------------------------------------------------------------------
# Unit tests (no SQLite substitute; verifies real PyMongo classes & contracts)
# ---------------------------------------------------------------------------


def test_mongodb_settings_validation_and_redaction() -> None:
    """Settings validate URI scheme, DB name, timeouts, and production requirements."""
    dev_cfg = Settings(
        MONGODB_URI="mongodb://localhost:27017",
        MONGODB_DB_NAME="documind_ai",
        MONGODB_CONNECT_TIMEOUT_MS=5000,
        MONGODB_SERVER_SELECTION_TIMEOUT_MS=5000,
    )
    assert dev_cfg.is_mongodb_configured is True
    assert dev_cfg.MONGODB_DB_NAME == "documind_ai"

    srv_cfg = Settings(MONGODB_URI="mongodb+srv://cluster0.example.mongodb.net/")
    assert srv_cfg.is_mongodb_configured is True

    secret_uri = "http://admin:SuperSecretPass@db.internal:27017"
    with pytest.raises(ValueError) as bad_scheme:
        Settings(MONGODB_URI=secret_uri)
    assert "SuperSecretPass" not in str(bad_scheme.value)
    assert "mongodb://" in str(bad_scheme.value)

    with pytest.raises(ValueError, match="hostname"):
        Settings(MONGODB_URI="mongodb://")

    with pytest.raises(ValueError, match="MONGODB_DB_NAME"):
        Settings(MONGODB_DB_NAME="invalid.db/name")

    with pytest.raises(ValueError):
        Settings(MONGODB_CONNECT_TIMEOUT_MS=0)

    with pytest.raises(ValueError):
        Settings(MONGODB_SERVER_SELECTION_TIMEOUT_MS=-10)

    with pytest.raises(ValueError, match="MONGODB_URI"):
        Settings(
            ENVIRONMENT="production",
            DEBUG=False,
            SECRET_KEY="test-prod-key-alpha-beta-gamma-0123456789",
            GEMINI_API_KEY="fixture-nonreal-gemini-token-012345",
            FRONTEND_URL="https://app.example.com",
            MONGODB_URI="",
        )


def test_create_async_mongo_client_requires_configuration_and_uses_timeouts() -> None:
    """create_async_mongo_client returns pymongo.AsyncMongoClient or raises ConfigurationError."""
    unconfigured = Settings(MONGODB_URI="")
    with pytest.raises(ConfigurationError):
        create_async_mongo_client(unconfigured)

    cfg = Settings(
        MONGODB_URI="mongodb://127.0.0.1:27017",
        MONGODB_DB_NAME="documind_ai",
        MONGODB_CONNECT_TIMEOUT_MS=2500,
        MONGODB_SERVER_SELECTION_TIMEOUT_MS=3000,
    )

    async def _create_and_close() -> tuple[bool, bool]:
        client = create_async_mongo_client(cfg)
        is_async_client = isinstance(client, AsyncMongoClient)
        db = client[cfg.MONGODB_DB_NAME]
        is_async_db = isinstance(db, AsyncDatabase)
        await client.aclose()
        return is_async_client, is_async_db

    is_client, is_db = asyncio.run(_create_and_close())
    assert is_client is True
    assert is_db is True


def test_collection_index_definitions_cover_schema_without_redundant_id_indexes() -> None:
    """COLLECTION_INDEXES covers all 11 collections with exact unique & TTL specs."""
    expected_collections = {
        USERS_COLLECTION,
        REVOKED_TOKENS_COLLECTION,
        DOCUMENTS_COLLECTION,
        DOCUMENT_PAGES_COLLECTION,
        DOCUMENT_CHUNKS_COLLECTION,
        DOCUMENT_SUMMARIES_COLLECTION,
        DOCUMENT_INSIGHTS_COLLECTION,
        SUGGESTED_QUESTIONS_COLLECTION,
        CHAT_SESSIONS_COLLECTION,
        CHAT_MESSAGES_COLLECTION,
        COUNTERS_COLLECTION,
    }
    assert set(COLLECTION_INDEXES.keys()) == expected_collections
    assert COLLECTION_INDEXES[COUNTERS_COLLECTION] == []

    def by_name(coll: str) -> dict[str, dict]:
        return {m.document["name"]: m.document for m in COLLECTION_INDEXES[coll]}

    # Unique & TTL guarantees
    assert by_name(USERS_COLLECTION)["uq_users_email"]["unique"] is True
    assert list(by_name(USERS_COLLECTION)["uq_users_email"]["key"].items()) == [("email", ASCENDING)]

    revoked = by_name(REVOKED_TOKENS_COLLECTION)
    assert revoked["uq_revoked_tokens_jti"]["unique"] is True
    assert revoked["ttl_revoked_tokens_expires_at"]["expireAfterSeconds"] == 0

    assert by_name(DOCUMENTS_COLLECTION)["uq_documents_stored_filename"]["unique"] is True
    assert list(by_name(DOCUMENTS_COLLECTION)["ix_documents_owner_created_at"]["key"].items()) == [
        ("owner_id", ASCENDING),
        ("created_at", DESCENDING),
    ]

    pages = by_name(DOCUMENT_PAGES_COLLECTION)
    assert pages["uq_document_pages_doc_page"]["unique"] is True
    assert list(pages["uq_document_pages_doc_page"]["key"].items()) == [
        ("document_id", ASCENDING),
        ("page_number", ASCENDING),
    ]

    chunks = by_name(DOCUMENT_CHUNKS_COLLECTION)
    assert chunks["uq_document_chunks_faiss_id"]["unique"] is True
    assert chunks["uq_document_chunks_doc_idx"]["unique"] is True
    assert "uq_document_chunks_chunk_uid" not in chunks  # _id already guarantees uniqueness

    assert by_name(DOCUMENT_SUMMARIES_COLLECTION)["uq_document_summaries_doc_type"]["unique"] is True
    assert by_name(DOCUMENT_INSIGHTS_COLLECTION)["uq_document_insights_doc_id"]["unique"] is True
    assert by_name(SUGGESTED_QUESTIONS_COLLECTION)["uq_suggested_questions_doc_hash"]["unique"] is True

    # Ensure no redundant _id unique indexes anywhere
    for coll, models in COLLECTION_INDEXES.items():
        for model in models:
            assert list(model.document["key"].keys()) != ["_id"], f"Redundant _id index on {coll}"


def test_ensure_indexes_is_idempotent_across_repeated_calls() -> None:
    """ensure_indexes creates named indexes across collections and succeeds repeatedly."""
    fake_db = FakeAsyncDatabase()

    async def _run() -> None:
        first = await ensure_indexes(fake_db)  # type: ignore[arg-type]
        second = await ensure_indexes(fake_db)  # type: ignore[arg-type]
        assert first == second
        assert first[COUNTERS_COLLECTION] == []
        assert "uq_users_email" in first[USERS_COLLECTION]
        assert "ttl_revoked_tokens_expires_at" in first[REVOKED_TOKENS_COLLECTION]
        assert "uq_document_chunks_faiss_id" in first[DOCUMENT_CHUNKS_COLLECTION]

    asyncio.run(_run())


def test_mongo_lifecycle_ping_timeout_recovery_and_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lifecycle covers single-client reuse, timeout, startup outage + retry recovery, and aclose."""
    fake_client = FakeAsyncMongoClient()
    created_clients: list[FakeAsyncMongoClient] = []

    def _fake_factory(_cfg=None):
        created_clients.append(fake_client)
        return fake_client

    monkeypatch.setattr("app.database.mongo.create_async_mongo_client", _fake_factory)
    cfg = Settings(
        MONGODB_URI="mongodb://127.0.0.1:27017",
        MONGODB_DB_NAME="documind_ai",
        MONGODB_CONNECT_TIMEOUT_MS=200,
        MONGODB_SERVER_SELECTION_TIMEOUT_MS=200,
    )

    async def _run() -> None:
        app = FastAPI()
        # 1) Simulate MongoDB unreachable at startup
        fake_client.admin.reachable = False
        manager = await startup_mongo(app, cfg=cfg)
        assert manager.connection_status == "unavailable"
        assert manager.indexes_ready is False
        assert manager.index_status == "not_initialized"

        # 2) Simulate ping timeout -> unavailable
        fake_client.admin.reachable = True
        fake_client.admin.delay_seconds = 1.5
        status_timeout, latency_timeout = await manager.ping()
        assert status_timeout == "unavailable"
        assert latency_timeout is None

        # 3) MongoDB recovers -> guarded retry initializes indexes once
        fake_client.admin.delay_seconds = 0.0
        recovered = await manager.probe_status(probe_connection=True, retry_indexes=True)
        assert recovered.connection_status == "connected"
        assert recovered.indexes_ready is True
        assert recovered.index_status == "ready"
        assert recovered.ping_latency_ms is not None and recovered.ping_latency_ms >= 0.0

        # Subsequent get_mongo_database reuses the exact same client
        fake_request = SimpleNamespace(app=app)
        db_handle = await get_mongo_database(fake_request)  # type: ignore[arg-type]
        assert db_handle is fake_client.db
        assert len(created_clients) == 1

        # 4) Shutdown closes client and resets readiness state
        await shutdown_mongo(app)
        assert fake_client.closed is True
        assert manager.indexes_ready is False
        assert manager.index_status == "not_initialized"

    asyncio.run(_run())


def test_cross_event_loop_client_sharing_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Using a loop-bound MongoLifecycleManager from another event loop raises RuntimeError."""
    fake_client = FakeAsyncMongoClient()
    monkeypatch.setattr("app.database.mongo.create_async_mongo_client", lambda _cfg=None: fake_client)
    cfg = Settings(MONGODB_URI="mongodb://127.0.0.1:27017", MONGODB_DB_NAME="documind_ai")
    manager = MongoLifecycleManager(cfg=cfg)

    async def _init() -> None:
        await manager.ping()

    async def _reuse_on_other_loop() -> None:
        manager.get_database()

    asyncio.run(_init())
    with pytest.raises(RuntimeError, match="event loops"):
        asyncio.run(_reuse_on_other_loop())


def test_health_and_readiness_endpoints_with_mocked_mongo_states(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /health vs /ready and /api/v1/health/ready for reachable, unreachable, recovery, and index failure."""
    fake_client = FakeAsyncMongoClient()
    monkeypatch.setattr("app.database.mongo.create_async_mongo_client", lambda _cfg=None: fake_client)
    monkeypatch.setattr(settings, "MONGODB_URI", "mongodb://user:SecretCred@127.0.0.1:27017")
    monkeypatch.setattr(settings, "MONGODB_DB_NAME", "documind_ai")

    # Scenario A: MongoDB unavailable at startup, then restored later
    fake_client.admin.reachable = False
    app = create_application()
    with TestClient(app) as client:
        liveness = client.get("/health")
        assert liveness.status_code == 200
        assert liveness.json()["status"] == "ok"
        assert "SecretCred" not in liveness.text

        not_ready = client.get("/ready")
        assert not_ready.status_code == 503
        assert not_ready.json()["status"] == "not_ready"
        assert not_ready.json()["mongodb"]["connection_status"] == "unavailable"
        assert not_ready.json()["mongodb"]["indexes_ready"] is False
        assert "SecretCred" not in not_ready.text

        # MongoDB recovers -> /api/v1/health/ready retries index init and succeeds
        fake_client.admin.reachable = True
        ready = client.get("/api/v1/health/ready")
        assert ready.status_code == 200
        body = ready.json()
        assert body["status"] == "ready"
        assert body["mongodb"]["connection_status"] == "connected"
        assert body["mongodb"]["indexes_ready"] is True
        assert body["mongodb"]["index_status"] == "ready"
        assert body["mongodb"]["ping_latency_ms"] is not None

    assert fake_client.closed is True

    # Scenario B: MongoDB reachable, but index creation fails -> readiness MUST stay 503
    failing_client = FakeAsyncMongoClient(db=FakeAsyncDatabase(failing_collection=DOCUMENTS_COLLECTION))
    monkeypatch.setattr("app.database.mongo.create_async_mongo_client", lambda _cfg=None: failing_client)
    app_fail = create_application()
    with TestClient(app_fail) as client_fail:
        ready_fail = client_fail.get("/ready")
        assert ready_fail.status_code == 503
        fail_body = ready_fail.json()
        assert fail_body["status"] == "not_ready"
        assert fail_body["mongodb"]["connection_status"] == "connected"
        assert fail_body["mongodb"]["indexes_ready"] is False
        assert fail_body["mongodb"]["index_status"] == "failed"


def test_pymongo_and_duplicate_key_exception_handlers_hide_sensitive_details() -> None:
    """PyMongoError -> 503 without secret leakage; DuplicateKeyError -> 409; AppException preserved."""
    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.get("/boom-pymongo")
    async def boom_pymongo() -> None:
        raise PyMongoError("connection failed to mongodb://admin:TopSecret99@internal-host:27017")

    @test_app.get("/boom-duplicate")
    async def boom_duplicate() -> None:
        raise DuplicateKeyError("E11000 duplicate key error collection: documind_ai.users index: uq_users_email")

    @test_app.get("/boom-app")
    async def boom_app() -> None:
        raise AppException(
            message="An account with this email address already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="email_already_registered",
        )

    with TestClient(test_app) as client:
        r_db = client.get("/boom-pymongo")
        assert r_db.status_code == 503
        assert r_db.json()["error"]["code"] == "database_unavailable"
        assert "TopSecret99" not in r_db.text
        assert "internal-host" not in r_db.text
        assert "mongodb://" not in r_db.text

        r_dup = client.get("/boom-duplicate")
        assert r_dup.status_code == 409
        assert r_dup.json()["error"]["code"] == "duplicate_resource"
        assert "E11000" not in r_dup.text

        r_app = client.get("/boom-app")
        assert r_app.status_code == 409
        assert r_app.json()["error"]["code"] == "email_already_registered"


def test_successful_startup_logs_info_without_warnings_and_configures_tls_ca_appropriately(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Healthy startup succeeds without warning logs; certifi CA applies only to TLS/SRV URIs."""
    fake_client = FakeAsyncMongoClient()
    monkeypatch.setattr("app.database.mongo.create_async_mongo_client", lambda _cfg=None: fake_client)
    monkeypatch.setattr(settings, "MONGODB_URI", "mongodb+srv://cluster.example.mongodb.net/")
    monkeypatch.setattr(settings, "MONGODB_DB_NAME", "documind_ai")

    with caplog.at_level(logging.INFO, logger="app.database.mongo"):
        app = create_application()
        with TestClient(app) as client:
            liveness = client.get("/health")
            assert liveness.status_code == 200
            # /health without probe_db does not perform extra database pings
            assert fake_client.admin.ping_count == 1
            ready = client.get("/ready")
            assert ready.status_code == 200
            assert fake_client.admin.ping_count == 2
            assert ready.json()["mongodb"]["indexes_ready"] is True

    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings == []
    infos = [r.message for r in caplog.records if r.levelno == logging.INFO]
    assert any("MongoDB startup ping succeeded" in msg for msg in infos)

    # Verify tlsCAFile helper behavior for SRV vs explicit CA vs plain local URI
    from app.database.mongo import _should_use_certifi_ca

    assert _should_use_certifi_ca("mongodb+srv://cluster0.example.mongodb.net/") is True
    assert _should_use_certifi_ca("mongodb://127.0.0.1:27017/?tls=true") is True
    assert _should_use_certifi_ca("mongodb+srv://cluster0.example.mongodb.net/?tlsCAFile=/tmp/ca.pem") is False
    assert _should_use_certifi_ca("mongodb://127.0.0.1:27017") is False


def test_startup_ping_preserves_server_selection_tls_and_dns_diagnostics_without_secret_leaks(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Wait headroom lets PyMongo ServerSelectionTimeoutError surface instead of raw TimeoutError."""
    cfg = Settings(
        MONGODB_URI="mongodb+srv://atlasuser:TopSecretPass99@cluster0.example.mongodb.net/",
        MONGODB_DB_NAME="documind_ai",
        MONGODB_CONNECT_TIMEOUT_MS=200,
        MONGODB_SERVER_SELECTION_TIMEOUT_MS=200,
    )

    class ErrorAdmin:
        def __init__(self, exc: BaseException, delay: float = 0.0) -> None:
            self.exc = exc
            self.delay = delay
            self.calls = 0

        async def command(self, cmd: str):
            assert cmd == "ping"
            self.calls += 1
            if self.delay > 0:
                await asyncio.sleep(self.delay)
            raise self.exc

    async def _run() -> None:
        # 1) Delay > serverSelectionTimeoutMS (0.2s) yet < outer headroom (0.7s) preserves ServerSelectionTimeoutError
        tls_exc = ServerSelectionTimeoutError(
            "SSL handshake failed: mongodb+srv://atlasuser:TopSecretPass99@host:27017 [SSL: TLSV1_ALERT_INTERNAL_ERROR]"
        )
        tls_client = FakeAsyncMongoClient()
        tls_client.admin = ErrorAdmin(tls_exc, delay=0.25)  # type: ignore[assignment]
        monkeypatch.setattr("app.database.mongo.create_async_mongo_client", lambda _cfg=None: tls_client)

        manager = MongoLifecycleManager(cfg=cfg)
        with caplog.at_level(logging.WARNING, logger="app.database.mongo"):
            state, latency = await manager.ping()
        assert state == "unavailable"
        assert latency is None
        assert manager.last_error_reason == "tls_alert_internal_error"
        assert "TopSecretPass99" not in caplog.text
        assert "tls_alert_internal_error" in caplog.text

        # 2) DNS/SRV resolution error classification
        caplog.clear()
        dns_exc = PyMongoConfigurationError("The DNS query name does not exist: _mongodb._tcp.example")
        tls_client.admin = ErrorAdmin(dns_exc)  # type: ignore[assignment]
        with caplog.at_level(logging.WARNING, logger="app.database.mongo"):
            state_dns, _ = await manager.ping()
        assert state_dns == "unavailable"
        assert manager.last_error_reason == "dns_resolution_failed"
        assert "dns_resolution_failed" in caplog.text
        await manager.shutdown()

        # 3) Fast transient NetworkTimeout / AutoReconnect recovers on single bounded retry
        class FlakyAdmin:
            def __init__(self, exc: BaseException) -> None:
                self.exc = exc
                self.calls = 0

            async def command(self, _cmd: str):
                self.calls += 1
                if self.calls == 1:
                    raise self.exc
                return {"ok": 1.0}

        flaky_client = FakeAsyncMongoClient()
        flaky_client.admin = FlakyAdmin(NetworkTimeout("transient socket hiccup"))  # type: ignore[assignment]
        monkeypatch.setattr("app.database.mongo.create_async_mongo_client", lambda _cfg=None: flaky_client)
        flaky_mgr = MongoLifecycleManager(cfg=cfg)
        snap = await flaky_mgr.startup()
        assert snap.connection_status == "connected"
        assert snap.indexes_ready is True
        assert flaky_client.admin.calls == 2
        await flaky_mgr.shutdown()

        reconnect_client = FakeAsyncMongoClient()
        reconnect_client.admin = FlakyAdmin(AutoReconnect("transient primary stepdown"))  # type: ignore[assignment]
        monkeypatch.setattr("app.database.mongo.create_async_mongo_client", lambda _cfg=None: reconnect_client)
        reconnect_mgr = MongoLifecycleManager(cfg=cfg)
        reconnect_snap = await reconnect_mgr.startup()
        assert reconnect_snap.connection_status == "connected"
        assert reconnect_client.admin.calls == 2
        await reconnect_mgr.shutdown()

        # 4) Persistent ConnectionFailure logs clean diagnostic and stays unavailable
        caplog.clear()
        down_client = FakeAsyncMongoClient()
        down_client.admin = ErrorAdmin(ConnectionFailure("connection refused"))  # type: ignore[assignment]
        monkeypatch.setattr("app.database.mongo.create_async_mongo_client", lambda _cfg=None: down_client)
        down_mgr = MongoLifecycleManager(cfg=cfg)
        with caplog.at_level(logging.WARNING, logger="app.database.mongo"):
            down_snap = await down_mgr.startup()
        assert down_snap.connection_status == "unavailable"
        assert down_mgr.last_error_reason == "connection_failure"
        await down_mgr.shutdown()

    asyncio.run(_run())


def test_multiple_startup_shutdown_cycles_reuse_and_cleanup_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multiple FastAPI startup/shutdown cycles allocate one client per cycle and close cleanly."""
    clients: list[FakeAsyncMongoClient] = []

    def _factory(_cfg=None) -> FakeAsyncMongoClient:
        c = FakeAsyncMongoClient()
        clients.append(c)
        return c

    monkeypatch.setattr("app.database.mongo.create_async_mongo_client", _factory)
    monkeypatch.setattr(settings, "MONGODB_URI", "mongodb://127.0.0.1:27017")
    monkeypatch.setattr(settings, "MONGODB_DB_NAME", "documind_ai")

    app = create_application()
    for cycle in range(3):
        with TestClient(app) as client:
            ready = client.get("/ready")
            assert ready.status_code == 200
            assert ready.json()["status"] == "ready"
            assert ready.json()["mongodb"]["indexes_ready"] is True
            assert len(clients) == cycle + 1
            assert clients[cycle].closed is False
        assert clients[cycle].closed is True


# ---------------------------------------------------------------------------
# Live MongoDB Integration Test (runs ONLY against a real reachable MongoDB)
# ---------------------------------------------------------------------------


def test_live_mongodb_lifecycle_indexes_and_uniqueness_if_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise real AsyncMongoClient, ping, ensure_indexes, unique & TTL enforcement when live DB exists."""
    candidate_uri = os.environ.get("TEST_MONGODB_URI", "mongodb://127.0.0.1:27017")

    probe_timeout = 5000 if "TEST_MONGODB_URI" in os.environ else 500

    async def _probe_live() -> bool:
        probe_client = AsyncMongoClient(
            candidate_uri,
            connectTimeoutMS=probe_timeout,
            serverSelectionTimeoutMS=probe_timeout,
        )
        try:
            await probe_client.admin.command("ping")
            return True
        except Exception:
            return False
        finally:
            await probe_client.aclose()

    if not asyncio.run(_probe_live()):
        pytest.skip(
            "No reachable live MongoDB server for TEST_MONGODB_URI; live integration test skipped."
        )

    temp_db_name = f"documind_m1_test_{uuid4().hex[:12]}"
    monkeypatch.setattr(settings, "MONGODB_URI", candidate_uri)
    monkeypatch.setattr(settings, "MONGODB_DB_NAME", temp_db_name)
    monkeypatch.setattr(settings, "MONGODB_CONNECT_TIMEOUT_MS", 5000)
    monkeypatch.setattr(settings, "MONGODB_SERVER_SELECTION_TIMEOUT_MS", 5000)

    try:
        app = create_application()
        with TestClient(app) as client:
            ready = client.get("/api/v1/health/ready")
            assert ready.status_code == 200
            body = ready.json()
            assert body["status"] == "ready"
            assert body["mongodb"]["connection_status"] == "connected"
            assert body["mongodb"]["indexes_ready"] is True

        async def _verify_real_indexes_and_constraints() -> None:
            direct = create_async_mongo_client(settings)
            try:
                db = direct[temp_db_name]
                # Idempotent re-run
                await ensure_indexes(db)

                user_indexes = await db[USERS_COLLECTION].index_information()
                assert user_indexes["uq_users_email"]["unique"] is True

                revoked_indexes = await db[REVOKED_TOKENS_COLLECTION].index_information()
                assert revoked_indexes["uq_revoked_tokens_jti"]["unique"] is True
                assert revoked_indexes["ttl_revoked_tokens_expires_at"]["expireAfterSeconds"] == 0

                # Real unique constraint enforcement on users.email
                await db[USERS_COLLECTION].insert_one(
                    {
                        "_id": str(uuid4()),
                        "email": "unique-check@example.com",
                        "created_at": datetime.now(timezone.utc),
                    }
                )
                with pytest.raises(DuplicateKeyError):
                    await db[USERS_COLLECTION].insert_one(
                        {
                            "_id": str(uuid4()),
                            "email": "unique-check@example.com",
                            "created_at": datetime.now(timezone.utc),
                        }
                    )
            finally:
                await direct.drop_database(temp_db_name)
                await direct.aclose()

        asyncio.run(_verify_real_indexes_and_constraints())
    finally:
        async def _cleanup() -> None:
            c = AsyncMongoClient(candidate_uri, serverSelectionTimeoutMS=1000)
            try:
                await c.drop_database(temp_db_name)
            except Exception:
                pass
            finally:
                await c.aclose()

        asyncio.run(_cleanup())
