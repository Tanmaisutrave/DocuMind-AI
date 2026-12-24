"""Pydantic schemas for user registration, login, profile, and logout."""

from datetime import datetime
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
    """Profile update payload preserving full_name-only calls and optional validated email."""

    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    email: str | None = Field(default=None, min_length=5, max_length=255)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, value: str | None) -> str | None:
        """Trim and validate full_name when provided."""
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str | None) -> str | None:
        """Normalize and validate email address when provided."""
        if value is None:
            return None
        return _normalize_and_validate_email(value)

    @model_validator(mode="after")
    def ensure_at_least_one_field(self) -> "UserUpdateRequest":
        """Require at least one mutable profile field in PATCH requests."""
        if self.full_name is None and self.email is None:
            raise ValueError("At least one field (full_name or email) must be provided.")
        return self


class AuthenticatedUser(BaseModel):
    """Authoritative authenticated user loaded from MongoDB (never exposes password hashes)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    full_name: str
    email: str
    is_active: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime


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
