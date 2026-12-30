"""Async MongoDB lifecycle management, database accessor, health probes, and index setup."""

import asyncio
from dataclasses import dataclass
import logging
import time
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, Request
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import (
    AutoReconnect,
    ConfigurationError as PyMongoConfigurationError,
    ConnectionFailure,
    NetworkTimeout,
    OperationFailure,
    PyMongoError,
    ServerSelectionTimeoutError,
)

try:
    import certifi
except ImportError:  # pragma: no cover - optional fallback if certifi absent
    certifi = None  # type: ignore[assignment]

from app.core.config import Settings, settings
from app.core.exceptions import ConfigurationError
from app.database.indexes import ensure_indexes

logger = logging.getLogger(__name__)

MongoConnectionState = Literal["not_configured", "configured", "connected", "unavailable"]
MongoIndexState = Literal["not_initialized", "ready", "failed"]
_TRANSIENT_FAST_RETRY_ERRORS = (AutoReconnect, NetworkTimeout, OSError)


@dataclass(frozen=True)
class MongoStatusSnapshot:
    """Safe, non-secret snapshot of MongoDB configuration, ping, and index readiness."""

    configured: bool
    database_name: str
    connection_status: MongoConnectionState
    indexes_ready: bool
    index_status: MongoIndexState
    ping_latency_ms: float | None = None


def _should_use_certifi_ca(mongodb_uri: str) -> bool:
    """Use certifi CA bundle for TLS/SRV URIs unless caller already configured tlsCAFile."""
    if certifi is None:
        return False
    lowered = mongodb_uri.strip().lower()
    parsed = urlsplit(mongodb_uri.strip())
    query = {k.lower(): [v.lower() for v in vals] for k, vals in parse_qs(parsed.query).items()}
    if "tlscafile" in query or "ssl_ca_certs" in query:
        return False
    if lowered.startswith("mongodb+srv://"):
        return True
    return query.get("tls") == ["true"] or query.get("ssl") == ["true"]


def _classify_mongo_ping_error(exc: BaseException) -> tuple[str, str]:
    """Return a non-secret failure code and safe guidance for a MongoDB ping failure."""
    lowered = str(exc).lower()
    if "tlsv1 alert internal error" in lowered or "tlsv1_alert_internal_error" in lowered:
        return (
            "tls_alert_internal_error",
            "TLS handshake rejected by MongoDB host (check Atlas IP Access List or paused cluster state).",
        )
    if "ssl handshake failed" in lowered or "tlsv1" in lowered or "certificate" in lowered:
        return (
            "tls_handshake_failed",
            "MongoDB TLS/SSL handshake failed.",
        )
    if "nxdomain" in lowered or "nameserver" in lowered or "could not resolve" in lowered or "dns" in lowered:
        return (
            "dns_resolution_failed",
            "MongoDB DNS/SRV hostname resolution failed.",
        )
    if isinstance(exc, ServerSelectionTimeoutError):
        return (
            "server_selection_timeout",
            "MongoDB server selection timed out before locating an available node.",
        )
    if isinstance(exc, NetworkTimeout):
        return (
            "network_timeout",
            "MongoDB network operation timed out.",
        )
    if isinstance(exc, ConnectionFailure):
        return (
            "connection_failure",
            "Unable to establish a MongoDB connection.",
        )
    if isinstance(exc, OperationFailure):
        return (
            "operation_failure",
            "MongoDB rejected the authentication or ping command.",
        )
    if isinstance(exc, (PyMongoConfigurationError, ConfigurationError)):
        return (
            "configuration_error",
            "MongoDB client or DNS configuration failed.",
        )
    if isinstance(exc, TimeoutError):
        return (
            "ping_timeout",
            "MongoDB ping exceeded its outer timeout budget.",
        )
    if isinstance(exc, OSError):
        return (
            "network_io_error",
            "Network I/O error while reaching MongoDB.",
        )
    return (
        "unexpected_mongo_error",
        "MongoDB ping failed due to an unexpected driver error.",
    )


def create_async_mongo_client(cfg: Settings | None = None) -> AsyncMongoClient:
    """Create an AsyncMongoClient bound to the caller's running event loop."""
    active_cfg = cfg or settings
    if not active_cfg.is_mongodb_configured:
        raise ConfigurationError(
            "MONGODB_URI is not configured. Set it in backend/.env before accessing MongoDB."
        )
    client_kwargs: dict[str, object] = {
        "tz_aware": True,
        "connectTimeoutMS": active_cfg.MONGODB_CONNECT_TIMEOUT_MS,
        "serverSelectionTimeoutMS": active_cfg.MONGODB_SERVER_SELECTION_TIMEOUT_MS,
    }
    if _should_use_certifi_ca(active_cfg.MONGODB_URI):
        client_kwargs["tlsCAFile"] = certifi.where()
    return AsyncMongoClient(active_cfg.MONGODB_URI, **client_kwargs)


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
        self.last_error_reason: str | None = None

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
            self.last_error_reason = None
            return self.connection_status, None

        # Give PyMongo's own serverSelectionTimeoutMS room to surface specific
        # ServerSelectionTimeoutError / TLS / DNS diagnostics before asyncio.wait_for cuts off.
        select_sec = self._cfg.MONGODB_SERVER_SELECTION_TIMEOUT_MS / 1000.0
        outer_buffer_sec = max(0.5, min(3.0, select_sec))
        timeout_sec = max(0.2, select_sec + outer_buffer_sec)

        started = time.perf_counter()
        try:
            client = self._ensure_client()
            await asyncio.wait_for(client.admin.command("ping"), timeout=timeout_sec)
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            self.connection_status = "connected"
            self.last_ping_latency_ms = latency_ms
            self.last_error_reason = None
            return self.connection_status, latency_ms
        except (PyMongoError, TimeoutError, OSError) as exc:
            reason_code, guidance = _classify_mongo_ping_error(exc)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if (
                isinstance(exc, _TRANSIENT_FAST_RETRY_ERRORS)
                and not isinstance(exc, TimeoutError)
                and elapsed_ms < 1000.0
            ):
                await asyncio.sleep(0.25)
                retry_started = time.perf_counter()
                try:
                    client = self._ensure_client()
                    await asyncio.wait_for(client.admin.command("ping"), timeout=timeout_sec)
                    latency_ms = round((time.perf_counter() - retry_started) * 1000.0, 2)
                    self.connection_status = "connected"
                    self.last_ping_latency_ms = latency_ms
                    self.last_error_reason = None
                    return self.connection_status, latency_ms
                except (PyMongoError, TimeoutError, OSError) as retry_exc:
                    exc = retry_exc
                    reason_code, guidance = _classify_mongo_ping_error(exc)

            logger.warning(
                "MongoDB ping failed (%s, reason=%s): %s",
                type(exc).__name__,
                reason_code,
                guidance,
            )
            self.connection_status = "unavailable"
            self.last_ping_latency_ms = None
            self.last_error_reason = reason_code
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
            self.last_error_reason = None
            return self.snapshot(probe_performed=False)

        conn_state, latency_ms = await self.ping()
        if conn_state == "connected":
            indexes_ok = await self.ensure_indexes_if_needed()
            logger.info(
                "MongoDB startup ping succeeded (database=%s, latency_ms=%.2f, indexes_ready=%s).",
                self._cfg.MONGODB_DB_NAME,
                latency_ms or 0.0,
                indexes_ok,
            )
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
        self.last_error_reason = None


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
