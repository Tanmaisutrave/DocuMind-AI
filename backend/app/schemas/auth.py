"""Pydantic schemas for user registration, login, profile, and logout."""

from datetime import datetime
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_and_validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_RE.match(cleaned) or len(cleaned) > 255:
        raise ValueError("Please provide a valid email address.")
    return cleaned


class UserRegisterRequest(BaseModel):
    """Registration payload."""

    full_name: str = Field(..., min_length=2, max_length=150)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, value: str) -> str:
        """Trim and verify full_name is non-empty."""
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        """Normalize email address to lowercase."""
        return _normalize_and_validate_email(value)


class UserLoginRequest(BaseModel):
    """Login payload."""

    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        """Normalize email address to lowercase."""
        return _normalize_and_validate_email(value)


class UserUpdateRequest(BaseModel):
    """Profile update payload."""

    full_name: str = Field(..., min_length=2, max_length=150)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, value: str) -> str:
        """Trim and validate full_name."""
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned


class UserResponse(BaseModel):
    """Safe public user profile (never exposes password hashes)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    full_name: str
    email: str
    is_active: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime


class AuthTokenResponse(BaseModel):
    """Login response containing bearer token metadata and user profile."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class LogoutResponse(BaseModel):
    """Confirmation payload after revoking active session token."""

    success: bool = True
    message: str
