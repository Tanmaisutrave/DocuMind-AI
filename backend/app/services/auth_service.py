"""Authentication service: registration, Argon2 login verification, rate limiting, and revocation."""

from collections import defaultdict, deque
from datetime import datetime, timezone
import time

from fastapi import status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import RevokedToken, User

# In-memory sliding window tracker for failed login attempts per client+email key
_FAILED_LOGIN_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)


def reset_login_rate_limits() -> None:
    """Clear login attempt counters (useful in test suites)."""
    _FAILED_LOGIN_ATTEMPTS.clear()


def _check_login_rate_limit(rate_key: str) -> None:
    now = time.monotonic()
    window = float(settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS)
    attempts = _FAILED_LOGIN_ATTEMPTS[rate_key]
    while attempts and (now - attempts[0] > window):
        attempts.popleft()
    if len(attempts) >= settings.LOGIN_RATE_LIMIT_MAX_ATTEMPTS:
        raise AppException(
            message="Too many failed login attempts. Please wait a minute before trying again.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="login_rate_limited",
        )


def _record_failed_login(rate_key: str) -> None:
    _FAILED_LOGIN_ATTEMPTS[rate_key].append(time.monotonic())


def _clear_failed_logins(rate_key: str) -> None:
    _FAILED_LOGIN_ATTEMPTS.pop(rate_key, None)


def normalize_email(email: str) -> str:
    """Normalize email addresses consistently."""
    return email.strip().lower()


def register_user(
    db: Session,
    full_name: str,
    email: str,
    password: str,
) -> User:
    """Create a new user with normalized email and Argon2 hashed password."""
    normalized_email = normalize_email(email)
    existing = db.execute(
        select(User).where(User.email == normalized_email)
    ).scalar_one_or_none()
    if existing is not None:
        raise AppException(
            message="An account with this email address already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="email_already_registered",
        )

    user = User(
        full_name=" ".join(full_name.split()),
        email=normalized_email,
        hashed_password=hash_password(password),
        is_active=True,
        is_verified=False,
    )
    try:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    except IntegrityError as exc:
        db.rollback()
        raise AppException(
            message="An account with this email address already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="email_already_registered",
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            message="Failed to register user account.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc


def authenticate_user(
    db: Session,
    email: str,
    password: str,
    client_ip: str = "unknown",
) -> tuple[User, str]:
    """Authenticate user credentials and issue a signed JWT access token."""
    normalized_email = normalize_email(email)
    rate_key = f"{client_ip}:{normalized_email}"
    _check_login_rate_limit(rate_key)

    user = db.execute(
        select(User).where(User.email == normalized_email)
    ).scalar_one_or_none()

    if user is None or not verify_password(password, user.hashed_password):
        _record_failed_login(rate_key)
        raise AppException(
            message="Invalid email address or password.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="invalid_credentials",
        )

    if not user.is_active:
        raise AppException(
            message="This account has been deactivated.",
            status_code=status.HTTP_403_FORBIDDEN,
            code="inactive_user",
        )

    _clear_failed_logins(rate_key)
    token = create_access_token(subject=user.id)
    return user, token


def revoke_token(db: Session, token_payload: dict) -> None:
    """Persist a token's jti into revoked_tokens so it cannot be reused before expiration."""
    jti = token_payload.get("jti")
    sub = token_payload.get("sub")
    exp = token_payload.get("exp")
    if not jti or not sub or exp is None:
        return

    existing = db.execute(
        select(RevokedToken).where(RevokedToken.jti == str(jti))
    ).scalar_one_or_none()
    if existing is not None:
        return

    expires_at = (
        datetime.fromtimestamp(float(exp), tz=timezone.utc)
        if isinstance(exp, (int, float))
        else exp
    )

    try:
        # Opportunistically purge expired revocation rows so table stays bounded
        now_utc = datetime.now(timezone.utc)
        db.execute(delete(RevokedToken).where(RevokedToken.expires_at < now_utc))
        db.add(
            RevokedToken(
                jti=str(jti),
                user_id=str(sub),
                expires_at=expires_at,
            )
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()


def is_token_revoked(db: Session, jti: str | None) -> bool:
    """Check whether a JWT ID has been explicitly revoked on logout."""
    if not jti:
        return False
    found = db.execute(
        select(RevokedToken.id).where(RevokedToken.jti == jti)
    ).scalar_one_or_none()
    return found is not None


def update_user_profile(db: Session, user: User, full_name: str) -> User:
    """Update mutable profile details for the authenticated user."""
    user.full_name = " ".join(full_name.split())
    try:
        db.commit()
        db.refresh(user)
        return user
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            message="Failed to update user profile.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc
