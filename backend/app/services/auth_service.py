"""Authentication service backed by MongoDB with Argon2, throttling, and token revocation."""

from collections import defaultdict, deque
from datetime import datetime, timezone
import logging
import time
from typing import Any
from uuid import uuid4

from fastapi import status
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.security import create_access_token, hash_password, verify_password
from app.database.indexes import REVOKED_TOKENS_COLLECTION, USERS_COLLECTION
from app.schemas.auth import AuthenticatedUser
from app.services.mysql_user_mirror import (
    ensure_mysql_email_available,
    ensure_mysql_user_mirror,
    sync_mysql_profile_update,
)

logger = logging.getLogger(__name__)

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


def to_auth_user(user_doc: dict[str, Any]) -> AuthenticatedUser:
    """Map an authoritative MongoDB user document to a hash-free AuthenticatedUser."""
    return AuthenticatedUser(
        id=str(user_doc["_id"]),
        full_name=str(user_doc["full_name"]),
        email=str(user_doc["email"]),
        is_active=bool(user_doc.get("is_active", True)),
        is_verified=bool(user_doc.get("is_verified", False)),
        created_at=user_doc["created_at"],
        updated_at=user_doc["updated_at"],
    )


async def get_user_doc_by_id(
    mongo_db: AsyncDatabase,
    user_id: str,
) -> dict[str, Any] | None:
    """Look up an authoritative MongoDB user document by UUID string."""
    try:
        return await mongo_db[USERS_COLLECTION].find_one({"_id": user_id})
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc


async def register_user(
    mongo_db: AsyncDatabase,
    full_name: str,
    email: str,
    password: str,
    mysql_db: Session | None = None,
) -> AuthenticatedUser:
    """Register a user in MongoDB and mirror to MySQL when transitional DB is active.

    True cross-database 2PC atomicity is not available; if MySQL mirror creation
    fails, compensating cleanup deletes the MongoDB user record and logs safe
    reconciliation details if cleanup itself fails.
    """
    normalized_email = normalize_email(email)
    try:
        existing = await mongo_db[USERS_COLLECTION].find_one(
            {"email": normalized_email},
            {"_id": 1},
        )
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if existing is not None:
        raise AppException(
            message="An account with this email address already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="email_already_registered",
        )

    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    hashed = await run_in_threadpool(hash_password, password)
    user_doc: dict[str, Any] = {
        "_id": user_id,
        "full_name": " ".join(full_name.split()),
        "email": normalized_email,
        "hashed_password": hashed,
        "is_active": True,
        "is_verified": False,
        "created_at": now,
        "updated_at": now,
    }

    try:
        await mongo_db[USERS_COLLECTION].insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise AppException(
            message="An account with this email address already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="email_already_registered",
        ) from exc
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if mysql_db is not None:
        try:
            await run_in_threadpool(ensure_mysql_user_mirror, mysql_db, user_doc)
        except Exception as mirror_exc:
            try:
                await mongo_db[USERS_COLLECTION].delete_one({"_id": user_id})
                logger.warning(
                    "MySQL mirror failed during registration and MongoDB record was rolled back "
                    "(user_id=%s, error=%s).",
                    user_id,
                    type(mirror_exc).__name__,
                )
            except Exception as comp_exc:
                logger.error(
                    "reconciliation_required operation=register_user user_id=%s "
                    "mirror_error=%s cleanup_error=%s",
                    user_id,
                    type(mirror_exc).__name__,
                    type(comp_exc).__name__,
                )
                raise AppException(
                    message=(
                        "Registration failed during compatibility synchronization and requires "
                        "reconciliation."
                    ),
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    code="registration_reconciliation_required",
                ) from mirror_exc
            raise

    return to_auth_user(user_doc)


async def authenticate_user(
    mongo_db: AsyncDatabase,
    email: str,
    password: str,
    client_ip: str = "unknown",
) -> tuple[AuthenticatedUser, str]:
    """Authenticate strictly against MongoDB `users` and issue a signed JWT."""
    normalized_email = normalize_email(email)
    rate_key = f"{client_ip}:{normalized_email}"
    _check_login_rate_limit(rate_key)

    try:
        user_doc = await mongo_db[USERS_COLLECTION].find_one({"email": normalized_email})
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    password_ok = False
    if user_doc is not None and user_doc.get("hashed_password"):
        password_ok = await run_in_threadpool(
            verify_password,
            password,
            str(user_doc["hashed_password"]),
        )

    if user_doc is None or not password_ok:
        _record_failed_login(rate_key)
        raise AppException(
            message="Invalid email address or password.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="invalid_credentials",
        )

    if not bool(user_doc.get("is_active", True)):
        raise AppException(
            message="This account has been deactivated.",
            status_code=status.HTTP_403_FORBIDDEN,
            code="inactive_user",
        )

    _clear_failed_logins(rate_key)
    auth_user = to_auth_user(user_doc)
    token = create_access_token(subject=auth_user.id)
    return auth_user, token


async def revoke_token(mongo_db: AsyncDatabase, token_payload: dict[str, Any]) -> None:
    """Persist a JWT jti into MongoDB `revoked_tokens` (idempotent on duplicate jti)."""
    jti = token_payload.get("jti")
    sub = token_payload.get("sub")
    exp = token_payload.get("exp")
    if not jti or not sub or exp is None:
        return

    expires_at = (
        datetime.fromtimestamp(float(exp), tz=timezone.utc)
        if isinstance(exp, (int, float))
        else exp
    )

    doc = {
        "jti": str(jti),
        "user_id": str(sub),
        "expires_at": expires_at,
        "revoked_at": datetime.now(timezone.utc),
    }

    try:
        await mongo_db[REVOKED_TOKENS_COLLECTION].insert_one(doc)
    except DuplicateKeyError:
        return
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc


async def is_token_revoked(mongo_db: AsyncDatabase, jti: str | None) -> bool:
    """Check whether a JWT ID has been explicitly revoked in MongoDB."""
    if not jti:
        return False
    try:
        found = await mongo_db[REVOKED_TOKENS_COLLECTION].find_one(
            {"jti": str(jti)},
            {"_id": 1},
        )
        return found is not None
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc


async def update_user_profile(
    mongo_db: AsyncDatabase,
    user_id: str,
    full_name: str | None = None,
    email: str | None = None,
    mysql_db: Session | None = None,
) -> AuthenticatedUser:
    """Update permitted profile fields in MongoDB and sync transitional MySQL mirror."""
    current_doc = await get_user_doc_by_id(mongo_db, user_id)
    if current_doc is None:
        raise AppException(
            message="Authenticated user account no longer exists.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="user_not_found",
        )

    prev_full_name = str(current_doc["full_name"])
    prev_email = normalize_email(str(current_doc["email"]))
    prev_updated_at = current_doc["updated_at"]

    next_full_name = (
        " ".join(full_name.split()) if full_name is not None else prev_full_name
    )
    next_email = normalize_email(email) if email is not None else prev_email
    now = datetime.now(timezone.utc)

    if next_email != prev_email:
        try:
            conflict_mongo = await mongo_db[USERS_COLLECTION].find_one(
                {"email": next_email, "_id": {"$ne": user_id}},
                {"_id": 1},
            )
        except PyMongoError as exc:
            raise AppException(
                message="Database service is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="database_unavailable",
            ) from exc
        if conflict_mongo is not None:
            raise AppException(
                message="An account with this email address already exists.",
                status_code=status.HTTP_409_CONFLICT,
                code="email_already_registered",
            )
        if mysql_db is not None:
            await run_in_threadpool(ensure_mysql_email_available, mysql_db, user_id, next_email)

    try:
        updated_doc = await mongo_db[USERS_COLLECTION].find_one_and_update(
            {"_id": user_id},
            {
                "$set": {
                    "full_name": next_full_name,
                    "email": next_email,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
    except DuplicateKeyError as exc:
        raise AppException(
            message="An account with this email address already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="email_already_registered",
        ) from exc
    except PyMongoError as exc:
        raise AppException(
            message="Database service is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    if updated_doc is None:
        raise AppException(
            message="Authenticated user account no longer exists.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="user_not_found",
        )

    if mysql_db is not None:
        try:
            await run_in_threadpool(sync_mysql_profile_update, mysql_db, updated_doc, prev_email)
        except Exception as mirror_exc:
            try:
                await mongo_db[USERS_COLLECTION].update_one(
                    {"_id": user_id},
                    {
                        "$set": {
                            "full_name": prev_full_name,
                            "email": prev_email,
                            "updated_at": prev_updated_at,
                        }
                    },
                )
                logger.warning(
                    "MySQL profile mirror sync failed and MongoDB profile was rolled back "
                    "(user_id=%s, error=%s).",
                    user_id,
                    type(mirror_exc).__name__,
                )
            except Exception as comp_exc:
                logger.error(
                    "reconciliation_required operation=update_user_profile user_id=%s "
                    "mirror_error=%s cleanup_error=%s",
                    user_id,
                    type(mirror_exc).__name__,
                    type(comp_exc).__name__,
                )
                raise AppException(
                    message=(
                        "Profile update failed during compatibility synchronization and requires "
                        "reconciliation."
                    ),
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    code="profile_reconciliation_required",
                ) from mirror_exc
            raise

    return to_auth_user(updated_doc)


async def ensure_mysql_mirror_for_user(
    mongo_db: AsyncDatabase,
    mysql_db: Session,
    user_id: str,
) -> None:
    """Ensure an existing authoritative MongoDB user has a MySQL mirror before FK-dependent ops."""
    user_doc = await get_user_doc_by_id(mongo_db, user_id)
    if user_doc is None:
        raise AppException(
            message="Authenticated user account no longer exists.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="user_not_found",
        )
    await run_in_threadpool(ensure_mysql_user_mirror, mysql_db, user_doc)
