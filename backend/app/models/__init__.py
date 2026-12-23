"""ORM models package. Import models here so Alembic autogenerate discovers them."""

from app.database.base import Base
from app.models.document import Document, DocumentChunk, DocumentPage
from app.models.intelligence import DocumentInsight, DocumentSummary, SuggestedQuestion

__all__ = [
    "Base",
    "Document",
    "DocumentChunk",
    "DocumentInsight",
    "DocumentPage",
    "DocumentSummary",
    "SuggestedQuestion",
]
