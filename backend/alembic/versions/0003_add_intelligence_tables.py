"""Add document_summaries, document_insights, and suggested_questions tables.

Revision ID: 0003_add_intelligence_tables
Revises: 0002_add_document_chunks
Create Date: 2026-12-23 18:55:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision: str = "0003_add_intelligence_tables"
down_revision: Union[str, Sequence[str], None] = "0002_add_document_chunks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create intelligence tables with unique constraints and cascading foreign keys."""
    op.create_table(
        "document_summaries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("summary_type", sa.String(length=32), nullable=False),
        sa.Column(
            "summary_text",
            sa.Text().with_variant(mysql.LONGTEXT(), "mysql"),
            nullable=False,
        ),
        sa.Column("limitations_note", sa.Text(), nullable=True),
        sa.Column("model_name", sa.String(length=128), nullable=False),
        sa.Column("source_char_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_summaries_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_summaries")),
        sa.UniqueConstraint(
            "document_id",
            "summary_type",
            name="uq_document_summaries_doc_type",
        ),
    )
    op.create_index(
        op.f("ix_document_summaries_document_id"),
        "document_summaries",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_summaries_owner_id"),
        "document_summaries",
        ["owner_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_summaries_summary_type"),
        "document_summaries",
        ["summary_type"],
        unique=False,
    )

    op.create_table(
        "document_insights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "insights_json",
            sa.Text().with_variant(mysql.LONGTEXT(), "mysql"),
            nullable=False,
        ),
        sa.Column("limitations_note", sa.Text(), nullable=True),
        sa.Column("model_name", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_insights_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_insights")),
        sa.UniqueConstraint("document_id", name="uq_document_insights_doc_id"),
    )
    op.create_index(
        op.f("ix_document_insights_document_id"),
        "document_insights",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_insights_owner_id"),
        "document_insights",
        ["owner_id"],
        unique=False,
    )

    op.create_table(
        "suggested_questions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("question_hash", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("model_name", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_suggested_questions_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_suggested_questions")),
        sa.UniqueConstraint(
            "document_id",
            "question_hash",
            name="uq_suggested_questions_doc_hash",
        ),
    )
    op.create_index(
        op.f("ix_suggested_questions_category"),
        "suggested_questions",
        ["category"],
        unique=False,
    )
    op.create_index(
        op.f("ix_suggested_questions_document_id"),
        "suggested_questions",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_suggested_questions_owner_id"),
        "suggested_questions",
        ["owner_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_suggested_questions_question_hash"),
        "suggested_questions",
        ["question_hash"],
        unique=False,
    )


def downgrade() -> None:
    """Drop suggested_questions, document_insights, and document_summaries tables."""
    op.drop_index(op.f("ix_suggested_questions_question_hash"), table_name="suggested_questions")
    op.drop_index(op.f("ix_suggested_questions_owner_id"), table_name="suggested_questions")
    op.drop_index(op.f("ix_suggested_questions_document_id"), table_name="suggested_questions")
    op.drop_index(op.f("ix_suggested_questions_category"), table_name="suggested_questions")
    op.drop_table("suggested_questions")

    op.drop_index(op.f("ix_document_insights_owner_id"), table_name="document_insights")
    op.drop_index(op.f("ix_document_insights_document_id"), table_name="document_insights")
    op.drop_table("document_insights")

    op.drop_index(op.f("ix_document_summaries_summary_type"), table_name="document_summaries")
    op.drop_index(op.f("ix_document_summaries_owner_id"), table_name="document_summaries")
    op.drop_index(op.f("ix_document_summaries_document_id"), table_name="document_summaries")
    op.drop_table("document_summaries")
