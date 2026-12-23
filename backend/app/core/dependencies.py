"""FastAPI authentication dependencies resolving verified user identity."""

from fastapi import Depends, Request, status
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.security import constant_time_equals, decode_access_token
from app.database.connection import get_db
from app.models.user import User
from app.services.auth_service import is_token_revoked

_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def extract_token_and_payload(request: Request) -> tuple[str, dict, bool]:
    """Extract and verify JWT from Authorization: Bearer header or HttpOnly cookie."""
    auth_header = request.headers.get("Authorization", "")
    used_cookie = False
    token = ""

    if auth_header:
        parts = auth_header.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise AppException(
                message="Invalid Authorization header format. Expected Bearer token.",
                status_code=status.HTTP_401_UNAUTHORIZED,
                code="invalid_auth_header",
            )
        token = parts[1].strip()
    else:
        cookie_token = request.cookies.get(settings.AUTH_COOKIE_NAME, "").strip()
        if cookie_token:
            token = cookie_token
            used_cookie = True

    if not token:
        raise AppException(
            message="Authentication required. Please sign in.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="not_authenticated",
        )

    if used_cookie and request.method.upper() in _STATE_CHANGING_METHODS:
        csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME, "")
        csrf_header = request.headers.get(settings.CSRF_HEADER_NAME, "")
        if (
            not csrf_cookie
            or not csrf_header
            or not constant_time_equals(csrf_cookie, csrf_header)
        ):
            raise AppException(
                message="CSRF verification failed.",
                status_code=status.HTTP_403_FORBIDDEN,
                code="csrf_validation_failed",
            )

    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError as exc:
        raise AppException(
            message="Your session has expired. Please sign in again.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="token_expired",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise AppException(
            message="Invalid authentication token.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="invalid_token",
        ) from exc

    return token, payload, used_cookie


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    """Resolve and validate the currently authenticated User from JWT."""
    _token, payload, _used_cookie = extract_token_and_payload(request)
    user_id = str(payload.get("sub") or "").strip()
    jti = payload.get("jti")

    if not user_id:
        raise AppException(
            message="Invalid token subject.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="invalid_token",
        )

    if is_token_revoked(db, jti):
        raise AppException(
            message="This session has been logged out. Please sign in again.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="token_revoked",
        )

    user = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None:
        raise AppException(
            message="Authenticated user account no longer exists.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="user_not_found",
        )
    if not user.is_active:
        raise AppException(
            message="User account is inactive.",
            status_code=status.HTTP_403_FORBIDDEN,
            code="inactive_user",
        )

    return user


def get_current_owner_id(
    current_user: User = Depends(get_current_user),
) -> str:
    """Return the authenticated user's ID as the authoritative owner_id."""
    return current_user.id
