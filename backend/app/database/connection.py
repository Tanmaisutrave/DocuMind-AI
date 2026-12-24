"""Lazy MySQL SQLAlchemy engine and session management."""

from collections.abc import Generator
import inspect

from fastapi import Request
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.exceptions import ConfigurationError

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Create or return the cached SQLAlchemy Engine for MySQL."""
    global _engine
    if _engine is not None:
        return _engine

    if not settings.is_database_configured:
        raise ConfigurationError(
            "DATABASE_URL is not configured. Set it in backend/.env before accessing the database."
        )

    connect_args = (
        {"connect_timeout": 5}
        if settings.DATABASE_URL.lower().startswith("mysql")
        else {}
    )

    _engine = create_engine(
        settings.DATABASE_URL,
        pool_pre_ping=True,
        pool_recycle=3600,
        pool_size=5,
        max_overflow=10,
        connect_args=connect_args,
        echo=settings.SQL_ECHO,
    )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Create or return the cached SQLAlchemy sessionmaker."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=get_engine(),
        )
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped database session for FastAPI route dependencies."""
    session_factory = get_session_factory()
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


def get_optional_mysql_db(request: Request) -> Generator[Session | None, None, None]:
    """Yield a transitional MySQL Session when configured or overridden, else None.

    Used strictly for transitional MySQL foreign-key compatibility (M2-M4) and runs
    in FastAPI's worker threadpool because this dependency is synchronous.
    """
    override = request.app.dependency_overrides.get(get_db)
    if override is not None:
        result = override()
        if inspect.isgenerator(result):
            try:
                yield next(result)
            finally:
                try:
                    next(result)
                except StopIteration:
                    pass
            return
        yield result
        return

    if not settings.is_database_configured:
        yield None
        return

    yield from get_db()


def check_database_status(probe_connection: bool = False) -> str:
    """Report database configuration/connectivity without crashing startup."""
    if not settings.is_database_configured:
        return "not_configured"
    if not probe_connection:
        return "configured"
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "connected"
    except SQLAlchemyError:
        return "unavailable"


def reset_database_state() -> None:
    """Dispose cached engine/session factory (primarily for tests)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
