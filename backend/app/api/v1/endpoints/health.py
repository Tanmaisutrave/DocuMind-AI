"""Health check endpoint for monitoring and readiness probes."""

from datetime import datetime, timezone

from fastapi import APIRouter, Query

from app.core.config import settings
from app.database.connection import check_database_status
from app.schemas.common import GeminiConfigStatus, HealthResponse

router = APIRouter(tags=["Health"])


def build_health_payload(probe_db: bool = False) -> HealthResponse:
    """Construct the health status payload without exposing secrets."""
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
    )


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Service health check",
    description="Returns service health, configured Gemini models, and database status.",
)
async def health_check(
    probe_db: bool = Query(
        default=False,
        description="When true, executes a lightweight SELECT 1 against the configured database.",
    ),
) -> HealthResponse:
    """Return current API v1 health information."""
    return build_health_payload(probe_db=probe_db)
