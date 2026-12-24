"""FastAPI application entry point for DocuMind AI."""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.endpoints.health import (
    build_health_payload_async,
    build_readiness_response,
)
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.database.connection import reset_database_state
from app.database.mongo import shutdown_mongo, startup_mongo
from app.schemas.common import HealthResponse, ReadinessResponse, RootResponse


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage MongoDB startup/index init and shutdown cleanup alongside MySQL engine reset."""
    await startup_mongo(app)
    yield
    await shutdown_mongo(app)
    reset_database_state()


def create_application() -> FastAPI:
    """Build and configure the FastAPI application instance."""
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "DocuMind AI backend API for AI-powered PDF document intelligence, "
            "semantic search, and grounded RAG Q&A."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    @app.get(
        "/",
        response_model=RootResponse,
        tags=["Root"],
        summary="API root information",
    )
    async def read_root() -> RootResponse:
        """Return basic service metadata and navigation links."""
        return RootResponse(
            service=settings.APP_NAME,
            version=settings.APP_VERSION,
            environment=settings.ENVIRONMENT,
            docs_url="/docs",
            health_url="/health",
            api_v1_prefix=settings.API_V1_PREFIX,
        )

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["Health"],
        summary="Root health check",
    )
    async def root_health_check(
        request: Request,
        probe_db: bool = False,
    ) -> HealthResponse:
        """Expose a root-level liveness/health endpoint alongside the versioned endpoint."""
        return await build_health_payload_async(request, probe_db=probe_db)

    @app.get(
        "/ready",
        response_model=ReadinessResponse,
        tags=["Health"],
        summary="Root readiness check",
    )
    async def root_readiness_check(request: Request) -> JSONResponse:
        """Expose a root-level readiness endpoint requiring live MongoDB and ready indexes."""
        return await build_readiness_response(request)

    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    return app


app = create_application()
