"""Transitional MySQL user mirror service for M2-M4 foreign-key compatibility.

MongoDB (`documind_ai.users`) is the sole authoritative authentication store.
Because legacy MySQL `chat_sessions.owner_id` retains a foreign key referencing
MySQL `users.id` until M5 migrates chat history, this module idempotently
mirrors MongoDB user records (with identical UUIDs and actual Argon2 password
hashes) into MySQL `users`.

IMPORTANT ARCHITECTURAL NOTE:
True cross-database distributed transactions (2PC / ACID atomicity across
MongoDB and MySQL) are not available. Callers in `auth_service.py` pair these
synchronous helpers (executed via `run_in_threadpool`) with compensating MongoDB
rollback and safe structured reconciliation logging if partial failures occur.
"""

from datetime import datetime, timezone
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.models.user import User


def _build_mysql_user(user_doc: dict[str, Any]) -> User:
    now = datetime.now(timezone.utc)
    return User(
        id=str(user_doc["_id"]),
        full_name=str(user_doc["full_name"]),
        email=str(user_doc["email"]).strip().lower(),
        hashed_password=str(user_doc["hashed_password"]),
        is_active=bool(user_doc.get("is_active", True)),
        is_verified=bool(user_doc.get("is_verified", False)),
        created_at=user_doc.get("created_at") or now,
        updated_at=user_doc.get("updated_at") or now,
    )


def ensure_mysql_user_mirror(mysql_db: Session, user_doc: dict[str, Any]) -> None:
    """Idempotently mirror an authoritative MongoDB user into MySQL `users`.

    Refuses to overwrite an existing MySQL row whose UUID or normalized email
    conflicts with the MongoDB user identity.
    """
    user_id = str(user_doc["_id"])
    normalized_email = str(user_doc["email"]).strip().lower()

    try:
        by_email = mysql_db.execute(
            select(User).where(User.email == normalized_email)
        ).scalar_one_or_none()
        if by_email is not None and by_email.id != user_id:
            raise AppException(
                message="Existing MySQL user account with this email belongs to a different UUID.",
                status_code=status.HTTP_409_CONFLICT,
                code="mysql_identity_conflict",
            )

        by_id = mysql_db.execute(
            select(User).where(User.id == user_id)
        ).scalar_one_or_none()
        if by_id is not None:
            if by_id.email.strip().lower() != normalized_email:
                raise AppException(
                    message="Existing MySQL user account ID conflicts with MongoDB email identity.",
                    status_code=status.HTTP_409_CONFLICT,
                    code="mysql_identity_conflict",
                )
            # Idempotent update of permitted fields including Argon2 hash parity
            by_id.full_name = str(user_doc["full_name"])
            by_id.hashed_password = str(user_doc["hashed_password"])
            by_id.is_active = bool(user_doc.get("is_active", True))
            by_id.is_verified = bool(user_doc.get("is_verified", False))
            if user_doc.get("updated_at") is not None:
                by_id.updated_at = user_doc["updated_at"]
            mysql_db.commit()
            return

        mysql_db.add(_build_mysql_user(user_doc))
        mysql_db.commit()
    except AppException:
        mysql_db.rollback()
        raise
    except IntegrityError as exc:
        mysql_db.rollback()
        raise AppException(
            message="MySQL user mirror encountered an identity or duplicate email conflict.",
            status_code=status.HTTP_409_CONFLICT,
            code="mysql_identity_conflict",
        ) from exc
    except SQLAlchemyError as exc:
        mysql_db.rollback()
        raise AppException(
            message="Failed to synchronize user compatibility mirror in MySQL.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc


def ensure_mysql_email_available(
    mysql_db: Session,
    user_id: str,
    new_email: str,
) -> None:
    """Verify no other MySQL user account already owns `new_email`."""
    normalized = new_email.strip().lower()
    try:
        conflict = mysql_db.execute(
            select(User).where(User.email == normalized, User.id != user_id)
        ).scalar_one_or_none()
        if conflict is not None:
            raise AppException(
                message="An account with this email address already exists.",
                status_code=status.HTTP_409_CONFLICT,
                code="email_already_registered",
            )
    except AppException:
        raise
    except SQLAlchemyError as exc:
        raise AppException(
            message="Failed to validate email availability against MySQL mirror.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc


def sync_mysql_profile_update(
    mysql_db: Session,
    updated_doc: dict[str, Any],
    previous_email: str,
) -> None:
    """Synchronize permitted MongoDB profile updates into MySQL `users` safely."""
    user_id = str(updated_doc["_id"])
    new_email = str(updated_doc["email"]).strip().lower()
    prev_email = previous_email.strip().lower()

    try:
        email_owner = mysql_db.execute(
            select(User).where(User.email == new_email, User.id != user_id)
        ).scalar_one_or_none()
        if email_owner is not None:
            raise AppException(
                message="An account with this email address already exists.",
                status_code=status.HTTP_409_CONFLICT,
                code="email_already_registered",
            )

        existing = mysql_db.execute(
            select(User).where(User.id == user_id)
        ).scalar_one_or_none()
        if existing is None:
            mysql_db.add(_build_mysql_user(updated_doc))
            mysql_db.commit()
            return

        current_mysql_email = existing.email.strip().lower()
        if current_mysql_email not in {prev_email, new_email}:
            raise AppException(
                message="Existing MySQL user account email conflicts with profile update.",
                status_code=status.HTTP_409_CONFLICT,
                code="mysql_identity_conflict",
            )

        existing.full_name = str(updated_doc["full_name"])
        existing.email = new_email
        existing.hashed_password = str(updated_doc["hashed_password"])
        existing.updated_at = updated_doc.get("updated_at") or datetime.now(timezone.utc)
        mysql_db.commit()
    except AppException:
        mysql_db.rollback()
        raise
    except IntegrityError as exc:
        mysql_db.rollback()
        raise AppException(
            message="An account with this email address already exists.",
            status_code=status.HTTP_409_CONFLICT,
            code="email_already_registered",
        ) from exc
    except SQLAlchemyError as exc:
        mysql_db.rollback()
        raise AppException(
            message="Failed to synchronize profile update to MySQL mirror.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_error",
        ) from exc
