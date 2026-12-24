"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
import secrets
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Centralized configuration for the DocuMind AI backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application metadata
    APP_NAME: str = "DocuMind AI"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"
    DEBUG: bool = True
    SQL_ECHO: bool = False
    API_V1_PREFIX: str = "/api/v1"

    # Google Gemini configuration (verified supported model identifiers)
    GEMINI_API_KEY: str = ""
    GEMINI_CHAT_MODEL: str = "gemini-3.6-flash"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"

    # MySQL database connection string
    DATABASE_URL: str = ""

    # JWT & security configuration
    SECRET_KEY: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, ge=1, le=10080)
    AUTH_COOKIE_NAME: str = "documind_access_token"
    CSRF_COOKIE_NAME: str = "documind_csrf_token"
    CSRF_HEADER_NAME: str = "X-CSRF-Token"
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS: int = Field(default=15, ge=3, le=200)
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=10, le=3600)

    # CORS / Frontend origin
    FRONTEND_URL: str = "http://localhost:5173"

    # File upload & local storage (never stored in system temp directories)
    UPLOAD_DIR: str = "storage/uploads"
    MAX_UPLOAD_SIZE_MB: int = Field(default=25, ge=1, le=200)

    # Chunking, embeddings & FAISS vector storage
    FAISS_DIR: str = "storage/faiss"
    CHUNK_SIZE: int = Field(default=1000, ge=100, le=8000)
    CHUNK_OVERLAP: int = Field(default=200, ge=0, le=2000)
    EMBEDDING_BATCH_SIZE: int = Field(default=32, ge=1, le=250)

    # RAG question-answering configuration
    RAG_TOP_K: int = Field(default=5, ge=1, le=20)
    RAG_SIMILARITY_THRESHOLD: float = Field(default=0.30, ge=0.0, le=1.0)
    RAG_MAX_QUESTION_LENGTH: int = Field(default=2000, ge=50, le=10000)
    RAG_MAX_CONTEXT_CHARS: int = Field(default=16000, ge=1000, le=100000)

    @property
    def upload_root_path(self) -> Path:
        """Resolve a persistent upload root path anchored inside the backend directory."""
        candidate = Path(self.UPLOAD_DIR)
        resolved = candidate.resolve() if candidate.is_absolute() else (BACKEND_ROOT / candidate).resolve()
        return resolved

    @property
    def faiss_root_path(self) -> Path:
        """Resolve a persistent FAISS index root path anchored inside the backend directory."""
        candidate = Path(self.FAISS_DIR)
        resolved = candidate.resolve() if candidate.is_absolute() else (BACKEND_ROOT / candidate).resolve()
        return resolved

    @property
    def max_upload_size_bytes(self) -> int:
        """Maximum allowed upload size in bytes."""
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    @field_validator("GEMINI_CHAT_MODEL", "GEMINI_EMBEDDING_MODEL")
    @classmethod
    def validate_non_empty_model_name(cls, value: str) -> str:
        """Ensure model names are non-empty strings."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Gemini model identifier must not be empty.")
        return cleaned

    @field_validator("FRONTEND_URL")
    @classmethod
    def normalize_frontend_url(cls, value: str) -> str:
        """Strip trailing slashes from configured frontend origin."""
        return value.strip().rstrip("/")

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        """Enforce strict security and MySQL requirements in production."""
        if self.ENVIRONMENT == "production":
            if self.DEBUG:
                raise ValueError("DEBUG must be false when ENVIRONMENT is 'production'.")
            if (
                "SECRET_KEY" not in self.model_fields_set
                or len(self.SECRET_KEY.strip()) < 32
                or "replace_with" in self.SECRET_KEY.lower()
            ):
                raise ValueError(
                    "An explicit SECRET_KEY (>= 32 chars) must be set in production."
                )
            if not self.DATABASE_URL.strip() or self.DATABASE_URL.strip().lower().startswith("sqlite"):
                raise ValueError(
                    "A valid MySQL DATABASE_URL must be configured in production (SQLite is disallowed)."
                )
        return self

    @property
    def cors_origins(self) -> list[str]:
        """Return deduplicated allowed CORS origins."""
        origins = [self.FRONTEND_URL] if self.FRONTEND_URL else []
        if self.ENVIRONMENT == "development":
            for local_origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
                if local_origin not in origins:
                    origins.append(local_origin)
        return origins

    @property
    def is_database_configured(self) -> bool:
        """Check whether a non-empty DATABASE_URL has been supplied."""
        return bool(self.DATABASE_URL and self.DATABASE_URL.strip())

    @property
    def is_gemini_configured(self) -> bool:
        """Check whether a non-placeholder GEMINI_API_KEY has been supplied."""
        key = self.GEMINI_API_KEY.strip()
        return bool(key and key != "your_gemini_api_key_here")


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()


settings = get_settings()
