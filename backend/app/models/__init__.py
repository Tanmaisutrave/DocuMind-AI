"""ORM models package. Import models here so Alembic autogenerate discovers them."""

from app.database.base import Base

__all__ = ["Base"]
