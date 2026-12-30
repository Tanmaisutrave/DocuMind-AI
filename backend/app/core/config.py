"""Application configuration loaded from environment variables."""

from functools import lru_cache
import ipaddress
from pathlib import Path
import re
import secrets
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
_INVALID_MONGO_DB_CHARS_RE = re.compile(r'[/\\. "$*<>:|?\x00-\x1f\x7f]')
_COMMON_PLACEHOLDER_MARKERS: tuple[str, ...] = (
    "replace_with",
    "your_",
    "changeme",
)


def _is_placeholder_value(value: str) -> bool:
    """Detect empty, whitespace-only, bracketed, or template placeholder secret strings."""
    cleaned = value.strip()
    if not cleaned:
        return True
    if "<" in cleaned and ">" in cleaned:
        return True
    lowered = cleaned.lower()
    return any(marker in lowered for marker in _COMMON_PLACEHOLDER_MARKERS)


def _is_valid_strict_secret_key(secret: str, explicitly_supplied: bool) -> bool:
    """Verify explicit, high-entropy, non-placeholder SECRET_KEY for staging/production."""
    if not explicitly_supplied:
        return False
    cleaned = secret.strip()
    if len(cleaned) < 32:
        return False
    if _is_placeholder_value(cleaned):
        return False
    if len(set(cleaned)) <= 1:
        return False
    return True


def _validate_strict_frontend_url(frontend_url: str) -> None:
    """Enforce explicit HTTPS non-wildcard non-loopback FRONTEND_URL for deployed envs."""
    cleaned = frontend_url.strip()
    if not cleaned or "*" in cleaned:
        raise ValueError(
            "FRONTEND_URL must be an explicit non-wildcard origin in staging and production."
        )

    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError(
            "FRONTEND_URL must use a valid 'https://' origin in staging and production."
        )

    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".localhost"):
        raise ValueError(
            "FRONTEND_URL must not use localhost or loopback origins in staging and production."
        )

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_loopback or ip.is_unspecified):
        raise ValueError(
            "FRONTEND_URL must not use loopback or unspecified IP origins in staging and production."
        )


class Settings(BaseSettings):
    """Centralized configuration for the DocuSense AI backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    # Application metadata
    APP_NAME: str = "DocuSense AI"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    # Google Gemini configuration (verified supported model identifiers)
    GEMINI_API_KEY: str = ""
    GEMINI_CHAT_MODEL: str = "gemini-3.8-flash"
    GEMINI_CHAT_FALLBACK_MODEL: str | None = "gemini-3.5-flash-lite"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    GEMINI_MAX_OUTPUT_TOKENS: int = Field(default=4096, ge=256, le=65536)
    GEMINI_THINKING_LEVEL: Literal["minimal", "low", "medium", "high"] | None = "low"
    GEMINI_CHAT_TIMEOUT_SECONDS: float = Field(default=40.0, ge=5.0, le=120.0)
    GEMINI_CHAT_MAX_RETRY_ATTEMPTS: int = Field(default=4, ge=1, le=6)

    # MongoDB configuration (PyMongo Async API)
    MONGODB_URI: str = ""
    MONGODB_DB_NAME: str = "documind_ai"
    MONGODB_CONNECT_TIMEOUT_MS: int = Field(default=5000, ge=100, le=60000)
    MONGODB_SERVER_SELECTION_TIMEOUT_MS: int = Field(default=5000, ge=100, le=60000)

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
    EMBEDDING_MIN_REQUEST_INTERVAL_SECONDS: float = Field(default=1.0, ge=0.0, le=60.0)
    EMBEDDING_MAX_RETRY_WAIT_SECONDS: float = Field(default=60.0, ge=1.0, le=120.0)
    EMBEDDING_MAX_RETRY_ATTEMPTS: int = Field(default=4, ge=1, le=8)

    # RAG question-answering configuration
    RAG_TOP_K: int = Field(default=5, ge=1, le=20)
    RAG_SIMILARITY_THRESHOLD: float = Field(default=0.30, ge=0.0, le=1.0)
    RAG_MAX_QUESTION_LENGTH: int = Field(default=2000, ge=50, le=10000)
    RAG_MAX_CONTEXT_CHARS: int = Field(default=10000, ge=1000, le=100000)
    RAG_REQUEST_DEADLINE_SECONDS: float = Field(default=70.0, ge=15.0, le=180.0)

    # Whole-document summarization configuration
    SUMMARY_CHAT_MODEL: str | None = None
    SUMMARY_FALLBACK_MODEL: str | None = "gemini-3.5-flash-lite"
    SUMMARY_THINKING_LEVEL: Literal["minimal", "low", "medium", "high"] | None = "low"
    SUMMARY_REQUEST_DEADLINE_SECONDS: float = Field(default=150.0, ge=15.0, le=300.0)
    SUMMARY_PER_CALL_TIMEOUT_SECONDS: float = Field(default=45.0, ge=5.0, le=120.0)
    SUMMARY_MAX_RETRY_ATTEMPTS: int = Field(default=3, ge=1, le=4)
    SUMMARY_BATCH_CHAR_LIMIT: int = Field(default=9000, ge=500, le=24000)
    SUMMARY_REDUCE_CHAR_LIMIT: int = Field(default=8000, ge=500, le=24000)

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

    @field_validator("SUMMARY_CHAT_MODEL", "GEMINI_CHAT_FALLBACK_MODEL", "SUMMARY_FALLBACK_MODEL")
    @classmethod
    def normalize_optional_summary_model(cls, value: str | None) -> str | None:
        """Allow None/blank (disables override/fallback) or strip explicit model identifier."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("FRONTEND_URL")
    @classmethod
    def normalize_frontend_url(cls, value: str) -> str:
        """Strip trailing slashes from configured frontend origin."""
        return value.strip().rstrip("/")

    @field_validator("MONGODB_URI")
    @classmethod
    def validate_mongodb_uri(cls, value: str) -> str:
        """Validate MongoDB URI scheme and host structure without logging secrets."""
        cleaned = value.strip()
        if not cleaned:
            return ""
        if not cleaned.startswith(("mongodb://", "mongodb+srv://")):
            raise ValueError(
                "MONGODB_URI must use the 'mongodb://' or 'mongodb+srv://' scheme."
            )
        parsed = urlsplit(cleaned)
        if not parsed.hostname:
            raise ValueError("MONGODB_URI must specify a valid hostname.")
        return cleaned

    @field_validator("MONGODB_DB_NAME")
    @classmethod
    def validate_mongodb_db_name(cls, value: str) -> str:
        """Validate MongoDB database name length and character restrictions."""
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 63:
            raise ValueError("MONGODB_DB_NAME must be between 1 and 63 characters.")
        if _INVALID_MONGO_DB_CHARS_RE.search(cleaned):
            raise ValueError("MONGODB_DB_NAME contains invalid MongoDB database characters.")
        return cleaned

    @model_validator(mode="after")
    def validate_deployed_settings(self) -> "Settings":
        """Enforce strict security, MongoDB, Gemini, and CORS rules in staging/production."""
        if self.ENVIRONMENT in ("staging", "production"):
            if self.DEBUG:
                raise ValueError(
                    "DEBUG must be false when ENVIRONMENT is 'staging' or 'production'."
                )
            if not _is_valid_strict_secret_key(
                self.SECRET_KEY,
                "SECRET_KEY" in self.model_fields_set,
            ):
                raise ValueError(
                    "An explicit, non-placeholder SECRET_KEY (>= 32 chars, non-repeated) "
                    "must be set in staging and production."
                )
            if not self.is_mongodb_configured:
                raise ValueError(
                    "A valid, non-placeholder MONGODB_URI must be configured in staging and production."
                )
            if not self.is_gemini_configured:
                raise ValueError(
                    "A valid, non-placeholder GEMINI_API_KEY must be configured in staging and production."
                )
            _validate_strict_frontend_url(self.FRONTEND_URL)
        return self

    @property
    def cors_origins(self) -> list[str]:
        """Return deduplicated allowed explicit CORS origins (never wildcards)."""
        origins = (
            [self.FRONTEND_URL]
            if self.FRONTEND_URL and "*" not in self.FRONTEND_URL
            else []
        )
        if self.ENVIRONMENT == "development":
            for local_origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
                if local_origin not in origins:
                    origins.append(local_origin)
        return origins

    @property
    def is_mongodb_configured(self) -> bool:
        """Check whether a non-placeholder MONGODB_URI has been supplied."""
        uri = self.MONGODB_URI.strip()
        if not uri:
            return False
        return not _is_placeholder_value(uri)

    @property
    def is_gemini_configured(self) -> bool:
        """Check whether a valid non-placeholder GEMINI_API_KEY has been supplied."""
        key = self.GEMINI_API_KEY.strip()
        if not key:
            return False
        return not _is_placeholder_value(key)


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()


settings = get_settings()
