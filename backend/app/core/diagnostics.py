"""Threadpool- and async-safe request correlation ID helpers for diagnostic logging."""

from contextlib import contextmanager
from contextvars import ContextVar, Token
import re
from typing import Iterator
from uuid import uuid4

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,64}$")

request_id_ctx: ContextVar[str] = ContextVar("documind_request_id", default="-")


def generate_request_id() -> str:
    """Generate a compact, log-safe correlation identifier."""
    return uuid4().hex[:16]


def resolve_request_id(candidate: str | None = None) -> str:
    """Validate an incoming correlation header or generate a safe fallback ID."""
    if candidate:
        cleaned = candidate.strip()
        if _SAFE_REQUEST_ID_RE.match(cleaned):
            return cleaned
    return generate_request_id()


def get_request_id() -> str:
    """Return the active request correlation ID (propagated into AnyIO threadpools)."""
    return request_id_ctx.get()


def ensure_request_id() -> tuple[str, Token[str] | None]:
    """Ensure a correlation ID exists for the current execution context."""
    current = request_id_ctx.get()
    if current and current != "-":
        return current, None
    new_id = generate_request_id()
    return new_id, request_id_ctx.set(new_id)


@contextmanager
def bind_request_id(candidate: str | None = None) -> Iterator[str]:
    """Context manager that binds a correlation ID cleanly and restores prior state."""
    req_id = resolve_request_id(candidate)
    token = request_id_ctx.set(req_id)
    try:
        yield req_id
    finally:
        request_id_ctx.reset(token)
