"""Shared Pydantic schemas for root, health, and error responses."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class RootResponse(BaseModel):
    """Response payload for the API root endpoint."""

    service: str
    version: str
    environment: str
    docs_url: str
    health_url: str
    api_v1_prefix: str


class GeminiConfigStatus(BaseModel):
    """Non-sensitive Gemini configuration summary."""

    configured: bool
    chat_model: str
    embedding_model: str


class HealthResponse(BaseModel):
    """Response payload for health check endpoints."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str
    timestamp: datetime
    database_status: str
    gemini: GeminiConfigStatus
