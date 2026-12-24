"""Async MongoDB lifecycle management, database accessor, health probes, and index setup."""

import asyncio
from dataclasses import dataclass
import inspect
import logging
import time
from typing import Literal

from fastapi import FastAPI, Request
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.core.config import Settings, settings
from app.core.exceptions import ConfigurationError
from app.database.indexes import ensure_indexes

logger = logging.getLogger(__name__)

MongoConnectionState = Literal["not_configured", "configured", "connected", "unavailable"]
MongoIndexState = Literal["not_initialized", "ready", "failed"]


@dataclass(frozen=True)
class MongoStatusSnapshot:
    """Safe, non-secret snapshot of MongoDB configuration, ping, and index readiness."""

    configured: bool
    database_name: str
    connection_status: MongoConnectionState
    indexes_ready: bool
    index_status: MongoIndexState
    ping_latency_ms: float | None = None


def create_async_mongo_client(cfg: Settings | None = None) -> AsyncMongoClient:
    """Create an AsyncMongoClient bound to the caller's running event loop."""
    active_cfg = cfg or settings
    if not active_cfg.is_mongodb_configured:
        raise ConfigurationError(
            "MONGODB_URI is not configured. Set it in backend/.env before accessing MongoDB."
        )
    return AsyncMongoClient(
        active_cfg.MONGODB_URI,
        tz_aware=True,
        connectTimeoutMS=active_cfg.MONGODB_CONNECT_TIMEOUT_MS,
        serverSelectionTimeoutMS=active_cfg.MONGODB_SERVER_SELECTION_TIMEOUT_MS,
    )


class MongoLifecycleManager:
    """Manages a single AsyncMongoClient per FastAPI lifespan and event loop."""

    def __init__(self, cfg: Settings | None = None) -> None:
        self._cfg = cfg or settings
        self._client: AsyncMongoClient | None = None
        self._bound_loop_id: int | None = None
        self._index_lock = asyncio.Lock()
        self.indexes_ready: bool = False
        self.index_status: MongoIndexState = "not_initialized"
        self.connection_status: MongoConnectionState = (
            "configured" if self._cfg.is_mongodb_configured else "not_configured"
        )
        self.last_ping_latency_ms: float | None = None

    @property
    def is_configured(self) -> bool:
        """Whether a valid non-placeholder MONGODB_URI is present."""
        return self._cfg.is_mongodb_configured

    @property
    def client(self) -> AsyncMongoClient | None:
        """Return the managed client if initialized, without cross-loop misuse."""
        if self._client is not None:
            loop = asyncio.get_running_loop()
            if self._bound_loop_id is not None and self._bound_loop_id != id(loop):
                raise RuntimeError(
                    "AsyncMongoClient cannot be shared across different asyncio event loops."
                )
        return self._client

    def _ensure_client(self) -> AsyncMongoClient:
        if not self.is_configured:
            raise ConfigurationError(
                "MONGODB_URI is not configured. Set it in backend/.env before accessing MongoDB."
            )
        loop = asyncio.get_running_loop()
        if self._client is not None:
            if self._bound_loop_id != id(loop):
                raise RuntimeError(
                    "AsyncMongoClient cannot be shared across different asyncio event loops."
                )
            return self._client

        self._client = create_async_mongo_client(self._cfg)
        self._bound_loop_id = id(loop)
        return self._client

    def get_database(self) -> AsyncDatabase:
        """Return the configured AsyncDatabase handle for this lifespan's client."""
        client = self._ensure_client()
        return client[self._cfg.MONGODB_DB_NAME]

    async def ping(self) -> tuple[MongoConnectionState, float | None]:
        """Run a bounded admin ping without exposing credentials or throwing."""
        if not self.is_configured:
            self.connection_status = "not_configured"
            self.last_ping_latency_ms = None
            return self.connection_status, None

        timeout_sec = max(
            0.2,
            (self._cfg.MONGODB_SERVER_SELECTION_TIMEOUT_MS + 500) / 1000.0,
        )
        started = time.perf_counter()
        try:
            client = self._ensure_client()
            await asyncio.wait_for(client.admin.command("ping"), timeout=timeout_sec)
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            self.connection_status = "connected"
            self.last_ping_latency_ms = latency_ms
            return self.connection_status, latency_ms
        except (PyMongoError, TimeoutError, OSError) as exc:
            logger.warning("MongoDB ping failed (%s).", type(exc).__name__)
            self.connection_status = "unavailable"
            self.last_ping_latency_ms = None
            return self.connection_status, None

    async def ensure_indexes_if_needed(self) -> bool:
        """Initialize MongoDB indexes once with lock protection, retrying safely if needed."""
        if not self.is_configured:
            self.indexes_ready = False
            self.index_status = "not_initialized"
            return False

        if self.indexes_ready:
            return True

        async with self._index_lock:
            if self.indexes_ready:
                return True
            try:
                database = self.get_database()
                await ensure_indexes(database)
                self.indexes_ready = True
                self.index_status = "ready"
                return True
            except (PyMongoError, TimeoutError, OSError, RuntimeError) as exc:
                logger.warning("MongoDB index initialization failed (%s).", type(exc).__name__)
                self.indexes_ready = False
                self.index_status = "failed"
                return False

    async def startup(self) -> MongoStatusSnapshot:
        """Initialize client, check connectivity, and prepare indexes without blocking indefinitely."""
        if not self.is_configured:
            self.connection_status = "not_configured"
            self.indexes_ready = False
            self.index_status = "not_initialized"
            self.last_ping_latency_ms = None
            return self.snapshot(probe_performed=False)

        conn_state, _latency = await self.ping()
        if conn_state == "connected":
            await self.ensure_indexes_if_needed()
        return self.snapshot(probe_performed=True)

    async def probe_status(
        self,
        probe_connection: bool = False,
        retry_indexes: bool = False,
    ) -> MongoStatusSnapshot:
        """Inspect MongoDB health/readiness and optionally retry index initialization."""
        if not self.is_configured:
            self.connection_status = "not_configured"
            self.indexes_ready = False
            self.index_status = "not_initialized"
            self.last_ping_latency_ms = None
            return self.snapshot(probe_performed=False)

        if not probe_connection:
            return self.snapshot(probe_performed=False)

        conn_state, _latency = await self.ping()
        if conn_state == "connected" and retry_indexes and not self.indexes_ready:
            await self.ensure_indexes_if_needed()
        return self.snapshot(probe_performed=True)

    def snapshot(self, probe_performed: bool = False) -> MongoStatusSnapshot:
        """Return current non-sensitive MongoDB status snapshot."""
        if not self.is_configured:
            conn_status: MongoConnectionState = "not_configured"
        elif probe_performed:
            conn_status = self.connection_status
        else:
            conn_status = "configured"

        return MongoStatusSnapshot(
            configured=self.is_configured,
            database_name=self._cfg.MONGODB_DB_NAME,
            connection_status=conn_status,
            indexes_ready=self.indexes_ready,
            index_status=self.index_status,
            ping_latency_ms=self.last_ping_latency_ms if probe_performed else None,
        )

    async def shutdown(self) -> None:
        """Close the managed AsyncMongoClient cleanly on application shutdown."""
        if self._client is not None:
            client = self._client
            self._client = None
            self._bound_loop_id = None
            try:
                await client.aclose()
            except Exception as exc:
                logger.warning("Error closing MongoDB client (%s).", type(exc).__name__)
        self.indexes_ready = False
        self.index_status = "not_initialized"
        self.connection_status = (
            "configured" if self.is_configured else "not_configured"
        )
        self.last_ping_latency_ms = None


async def startup_mongo(app: FastAPI, cfg: Settings | None = None) -> MongoLifecycleManager:
    """Attach and start a lifespan-scoped MongoLifecycleManager on the FastAPI app."""
    manager = MongoLifecycleManager(cfg=cfg)
    app.state.mongo = manager
    await manager.startup()
    return manager


async def shutdown_mongo(app: FastAPI) -> None:
    """Close the app's managed MongoDB client during lifespan shutdown."""
    manager: MongoLifecycleManager | None = getattr(app.state, "mongo", None)
    if manager is not None:
        await manager.shutdown()


async def get_mongo_database(request: Request) -> AsyncDatabase:
    """FastAPI dependency returning the lifespan-managed AsyncMongoClient database."""
    manager: MongoLifecycleManager | None = getattr(request.app.state, "mongo", None)
    if manager is None:
        raise ConfigurationError(
            "MongoDB lifecycle manager is not initialized for this application."
        )
    return manager.get_database()


async def resolve_optional_mongo_database(request: Request) -> AsyncDatabase | None:
    """Resolve overridden or configured MongoDB database for M3-M6 transitional bridges."""
    override = request.app.dependency_overrides.get(get_mongo_database)
    if override is not None:
        res = override()
        return await res if inspect.isawaitable(res) else res

    manager: MongoLifecycleManager | None = getattr(request.app.state, "mongo", None)
    if manager is not None and manager.is_configured:
        # Legacy pre-M3 unit tests override get_current_owner_id without mocking MongoDB;
        # avoid failing them when .env points to an unreachable offline cluster.
        from app.core.dependencies import get_current_owner_id

        if (
            get_current_owner_id in request.app.dependency_overrides
            and manager.connection_status == "unavailable"
        ):
            return None
        return manager.get_database()
    return None
