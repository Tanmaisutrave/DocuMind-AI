"""Idempotent MongoDB index definitions for all DocuSense AI collections."""

from typing import Final

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

USERS_COLLECTION: Final[str] = "users"
REVOKED_TOKENS_COLLECTION: Final[str] = "revoked_tokens"
DOCUMENTS_COLLECTION: Final[str] = "documents"
DOCUMENT_PAGES_COLLECTION: Final[str] = "document_pages"
DOCUMENT_CHUNKS_COLLECTION: Final[str] = "document_chunks"
DOCUMENT_SUMMARIES_COLLECTION: Final[str] = "document_summaries"
DOCUMENT_INSIGHTS_COLLECTION: Final[str] = "document_insights"
SUGGESTED_QUESTIONS_COLLECTION: Final[str] = "suggested_questions"
CHAT_SESSIONS_COLLECTION: Final[str] = "chat_sessions"
CHAT_MESSAGES_COLLECTION: Final[str] = "chat_messages"
COUNTERS_COLLECTION: Final[str] = "counters"

COLLECTION_INDEXES: Final[dict[str, list[IndexModel]]] = {
    USERS_COLLECTION: [
        IndexModel(
            [("email", ASCENDING)],
            unique=True,
            name="uq_users_email",
        ),
    ],
    REVOKED_TOKENS_COLLECTION: [
        IndexModel(
            [("jti", ASCENDING)],
            unique=True,
            name="uq_revoked_tokens_jti",
        ),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="ttl_revoked_tokens_expires_at",
        ),
        IndexModel(
            [("user_id", ASCENDING)],
            name="ix_revoked_tokens_user_id",
        ),
    ],
    DOCUMENTS_COLLECTION: [
        IndexModel(
            [("stored_filename", ASCENDING)],
            unique=True,
            name="uq_documents_stored_filename",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("created_at", DESCENDING)],
            name="ix_documents_owner_created_at",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("processing_status", ASCENDING)],
            name="ix_documents_owner_processing_status",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("embedding_status", ASCENDING)],
            name="ix_documents_owner_embedding_status",
        ),
    ],
    DOCUMENT_PAGES_COLLECTION: [
        IndexModel(
            [("document_id", ASCENDING), ("page_number", ASCENDING)],
            unique=True,
            name="uq_document_pages_doc_page",
        ),
        IndexModel(
            [("owner_id", ASCENDING)],
            name="ix_document_pages_owner_id",
        ),
    ],
    DOCUMENT_CHUNKS_COLLECTION: [
        IndexModel(
            [("faiss_id", ASCENDING)],
            unique=True,
            name="uq_document_chunks_faiss_id",
        ),
        IndexModel(
            [("document_id", ASCENDING), ("chunk_index", ASCENDING)],
            unique=True,
            name="uq_document_chunks_doc_idx",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("faiss_id", ASCENDING)],
            name="ix_document_chunks_owner_faiss_id",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("embedding_model", ASCENDING), ("content_hash", ASCENDING)],
            name="ix_document_chunks_dedup",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("document_id", ASCENDING)],
            name="ix_document_chunks_owner_doc",
        ),
    ],
    DOCUMENT_SUMMARIES_COLLECTION: [
        IndexModel(
            [("document_id", ASCENDING), ("summary_type", ASCENDING)],
            unique=True,
            name="uq_document_summaries_doc_type",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("document_id", ASCENDING), ("summary_type", ASCENDING)],
            name="ix_document_summaries_owner_doc_type",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("updated_at", DESCENDING)],
            name="ix_document_summaries_owner_updated",
        ),
        IndexModel(
            [("owner_id", ASCENDING)],
            name="ix_document_summaries_owner_id",
        ),
    ],
    DOCUMENT_INSIGHTS_COLLECTION: [
        IndexModel(
            [("document_id", ASCENDING)],
            unique=True,
            name="uq_document_insights_doc_id",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("document_id", ASCENDING)],
            name="ix_document_insights_owner_doc",
        ),
        IndexModel(
            [("owner_id", ASCENDING)],
            name="ix_document_insights_owner_id",
        ),
    ],
    SUGGESTED_QUESTIONS_COLLECTION: [
        IndexModel(
            [("document_id", ASCENDING), ("question_hash", ASCENDING)],
            unique=True,
            name="uq_suggested_questions_doc_hash",
        ),
        IndexModel(
            [("document_id", ASCENDING), ("display_order", ASCENDING)],
            name="ix_suggested_questions_doc_order",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("document_id", ASCENDING), ("display_order", ASCENDING)],
            name="ix_suggested_questions_owner_doc_order",
        ),
        IndexModel(
            [("owner_id", ASCENDING)],
            name="ix_suggested_questions_owner_id",
        ),
    ],
    CHAT_SESSIONS_COLLECTION: [
        IndexModel(
            [("owner_id", ASCENDING), ("updated_at", DESCENDING), ("created_at", DESCENDING)],
            name="ix_chat_sessions_owner_updated_created",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("created_at", DESCENDING)],
            name="ix_chat_sessions_owner_created",
        ),
    ],
    CHAT_MESSAGES_COLLECTION: [
        IndexModel(
            [("session_id", ASCENDING), ("created_at", ASCENDING), ("_id", ASCENDING)],
            name="ix_chat_messages_session_created_id",
        ),
        IndexModel(
            [
                ("owner_id", ASCENDING),
                ("session_id", ASCENDING),
                ("created_at", ASCENDING),
                ("_id", ASCENDING),
            ],
            name="ix_chat_messages_owner_session_created_id",
        ),
        IndexModel(
            [("owner_id", ASCENDING)],
            name="ix_chat_messages_owner_id",
        ),
    ],
    # String _id is already uniquely indexed by MongoDB; no redundant index required.
    COUNTERS_COLLECTION: [],
}


async def ensure_indexes(database: AsyncDatabase) -> dict[str, list[str]]:
    """Idempotently create required MongoDB indexes across all application collections."""
    created: dict[str, list[str]] = {}
    for collection_name, models in COLLECTION_INDEXES.items():
        if not models:
            created[collection_name] = []
            continue
        names = await database[collection_name].create_indexes(models)
        created[collection_name] = list(names)
    return created
