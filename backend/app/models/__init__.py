"""ORM models package. Import models here so Alembic autogenerate discovers them."""

from app.database.base import Base
from app.models.document import Document, DocumentPage

__all__ = ["Base", "Document", "DocumentPage"]
