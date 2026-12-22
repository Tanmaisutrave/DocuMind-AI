"""Tests for environment settings, security utilities, and lazy DB handling."""

import pytest

from app.core.config import Settings
from app.core.exceptions import ConfigurationError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.database.connection import check_database_status, get_engine, reset_database_state


def test_settings_defaults_and_validation() -> None:
    """Settings load cleanly with configurable Gemini models and CORS normalization."""
    cfg = Settings(
        FRONTEND_URL="http://localhost:5173/",
        GEMINI_CHAT_MODEL="gemini-3.6-flash",
        GEMINI_EMBEDDING_MODEL="gemini-embedding-001",
    )
    assert cfg.FRONTEND_URL == "http://localhost:5173"
    assert "http://localhost:5173" in cfg.cors_origins
    assert cfg.GEMINI_CHAT_MODEL == "gemini-3.6-flash"
    assert cfg.GEMINI_EMBEDDING_MODEL == "gemini-embedding-001"


def test_password_hashing_and_verification() -> None:
    """Argon2 password hashing produces verifiable digests."""
    raw = "StrongTestPass!2026"
    hashed = hash_password(raw)
    assert hashed != raw
    assert verify_password(raw, hashed) is True
    assert verify_password("WrongPassword", hashed) is False


def test_jwt_token_roundtrip() -> None:
    """JWT tokens encode and decode subject claims accurately."""
    token = create_access_token(subject="42", extra_claims={"role": "user"})
    payload = decode_access_token(token)
    assert payload["sub"] == "42"
    assert payload["role"] == "user"
    assert "exp" in payload


def test_database_engine_raises_clear_error_when_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Accessing DB engine without DATABASE_URL raises ConfigurationError cleanly."""
    reset_database_state()
    monkeypatch.setattr("app.database.connection.settings.DATABASE_URL", "")
    assert check_database_status(probe_connection=False) == "not_configured"
    with pytest.raises(ConfigurationError):
        get_engine()
