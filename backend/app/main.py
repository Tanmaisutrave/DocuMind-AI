"""FastAPI application entry point for DocuSense AI."""

from contextlib import asynccontextmanager
import logging
import sys
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.endpoints.health import (
    build_health_payload_async,
    build_readiness_response,
)
from app.api.v1.router import api_router
from app.core.config import Settings, settings
from app.core.diagnostics import request_id_ctx, resolve_request_id
from app.core.exceptions import register_exception_handlers
from app.database.mongo import shutdown_mongo, startup_mongo
from app.schemas.common import HealthResponse, ReadinessResponse, RootResponse


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage MongoDB startup/index init and shutdown cleanup."""
    cfg_override: Settings | None = getattr(app.state, "settings_override", None)
    await startup_mongo(app, cfg=cfg_override)
    yield
    await shutdown_mongo(app)


def _configure_app_logging() -> None:
    """Ensure app.* INFO diagnostics emit cleanly under Uvicorn without altering pytest caplog."""
    app_logger = logging.getLogger("app")
    if app_logger.level == logging.NOTSET:
        app_logger.setLevel(logging.INFO)
    root_logger = logging.getLogger()
    if (
        not app_logger.handlers
        and not root_logger.handlers
        and "pytest" not in sys.modules
    ):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s - %(message)s"))
        app_logger.addHandler(handler)
        app_logger.propagate = False


def create_application(cfg: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    _configure_app_logging()
    active_cfg = cfg or settings
    disable_api_docs = active_cfg.ENVIRONMENT == "production" and not active_cfg.DEBUG

    app = FastAPI(
        title=active_cfg.APP_NAME,
        version=active_cfg.APP_VERSION,
        description=(
            "DocuSense AI backend API for AI-powered PDF document intelligence, "
            "semantic search, and grounded RAG Q&A."
        ),
        docs_url=None if disable_api_docs else "/docs",
        redoc_url=None if disable_api_docs else "/redoc",
        openapi_url=None if disable_api_docs else "/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings_override = cfg

    app.add_middleware(
        CORSMiddleware,
        allow_origins=active_cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def attach_request_correlation_id(request: Request, call_next):
        req_id = resolve_request_id(request.headers.get("X-Request-ID"))
        token = request_id_ctx.set(req_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            return response
        finally:
            request_id_ctx.reset(token)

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
