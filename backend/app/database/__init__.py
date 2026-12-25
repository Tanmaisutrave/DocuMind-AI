"""Database package for MongoDB AsyncMongoClient lifecycle and index management."""

from app.database.indexes import COLLECTION_INDEXES, ensure_indexes
from app.database.mongo import (
    MongoLifecycleManager,
    create_async_mongo_client,
    get_mongo_database,
    shutdown_mongo,
    startup_mongo,
)

__all__ = [
    "COLLECTION_INDEXES",
    "MongoLifecycleManager",
    "create_async_mongo_client",
    "ensure_indexes",
    "get_mongo_database",
    "shutdown_mongo",
    "startup_mongo",
]
