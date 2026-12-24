"""Health and readiness endpoints for monitoring service and database state."""

from datetime import datetime, timezone

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.database.connection import check_database_status
from app.database.mongo import MongoLifecycleManager
from app.schemas.common import (
    GeminiConfigStatus,
    HealthResponse,
    MongoHealthStatus,
    ReadinessResponse,
)

router = APIRouter(tags=["Health"])


def _to_mongo_schema(manager: MongoLifecycleManager | None, snapshot=None) -> MongoHealthStatus:
    if snapshot is not None:
        return MongoHealthStatus(
            configured=snapshot.configured,
            database_name=snapshot.database_name,
            connection_status=snapshot.connection_status,
            indexes_ready=snapshot.indexes_ready,
            index_status=snapshot.index_status,
            ping_latency_ms=snapshot.ping_latency_ms,
        )
    if manager is not None:
        snap = manager.snapshot(probe_performed=False)
        return _to_mongo_schema(manager, snap)
    return MongoHealthStatus(
        configured=settings.is_mongodb_configured,
        database_name=settings.MONGODB_DB_NAME,
        connection_status="configured" if settings.is_mongodb_configured else "not_configured",
        indexes_ready=False,
        index_status="not_initialized",
        ping_latency_ms=None,
    )


def build_health_payload(probe_db: bool = False) -> HealthResponse:
    """Construct synchronous health status payload without exposing secrets."""
    return HealthResponse(
        status="ok",
        service=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        timestamp=datetime.now(timezone.utc),
        database_status=check_database_status(probe_connection=probe_db),
        gemini=GeminiConfigStatus(
            configured=settings.is_gemini_configured,
            chat_model=settings.GEMINI_CHAT_MODEL,
            embedding_model=settings.GEMINI_EMBEDDING_MODEL,
        ),
        mongodb=_to_mongo_schema(None),
    )


async def build_health_payload_async(
    request: Request,
    probe_db: bool = False,
) -> HealthResponse:
    """Construct health payload including optional bounded MySQL & MongoDB probes."""
    manager: MongoLifecycleManager | None = getattr(request.app.state, "mongo", None)
    mongo_snap = (
        await manager.probe_status(probe_connection=probe_db, retry_indexes=False)
        if manager is not None
        else None
    )
    return HealthResponse(
        status="ok",
        service=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        timestamp=datetime.now(timezone.utc),
        database_status=check_database_status(probe_connection=probe_db),
        gemini=GeminiConfigStatus(
            configured=settings.is_gemini_configured,
            chat_model=settings.GEMINI_CHAT_MODEL,
            embedding_model=settings.GEMINI_EMBEDDING_MODEL,
        ),
        mongodb=_to_mongo_schema(manager, mongo_snap),
    )


async def build_readiness_response(request: Request) -> JSONResponse:
    """Check MongoDB connectivity and index readiness, retrying index creation if needed."""
    manager: MongoLifecycleManager | None = getattr(request.app.state, "mongo", None)
    mongo_snap = (
        await manager.probe_status(probe_connection=True, retry_indexes=True)
        if manager is not None
        else None
    )
    mongo_status = _to_mongo_schema(manager, mongo_snap)
    is_ready = (
        mongo_status.configured
        and mongo_status.connection_status == "connected"
        and mongo_status.indexes_ready
    )
    payload = ReadinessResponse(
        status="ready" if is_ready else "not_ready",
        service=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        timestamp=datetime.now(timezone.utc),
        mongodb=mongo_status,
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload.model_dump(mode="json"),
    )


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Service liveness and configuration health check",
    description="Returns service health, configured Gemini models, and database status.",
)
async def health_check(
    request: Request,
    probe_db: bool = Query(
        default=False,
        description="When true, executes lightweight probes against configured databases.",
    ),
) -> HealthResponse:
    """Return current API v1 health information."""
    return await build_health_payload_async(request, probe_db=probe_db)


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Service readiness check (MongoDB + indexes)",
    description="Returns 200 only when MongoDB is reachable and required indexes are ready.",
)
async def readiness_check(request: Request) -> JSONResponse:
    """Verify live MongoDB ping and index readiness, retrying index setup if needed."""
    return await build_readiness_response(request)
