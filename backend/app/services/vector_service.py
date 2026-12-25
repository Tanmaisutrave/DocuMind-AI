"""Safe, pickle-free FAISS vector index persistence, updating, retrieval, and cleanup."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import threading
from typing import Sequence

import faiss
from fastapi import status
import numpy as np

from app.core.config import settings
from app.core.exceptions import AppException

_SAFE_OWNER_RE = re.compile(r"[^A-Za-z0-9_-]")
_LOCKS_GUARD = threading.Lock()
_OWNER_LOCKS: dict[str, threading.RLock] = {}


def _get_owner_lock(owner_id: str) -> threading.RLock:
    key = _sanitize_owner_dir_name(owner_id)
    with _LOCKS_GUARD:
        lock = _OWNER_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _OWNER_LOCKS[key] = lock
        return lock


@dataclass(frozen=True)
class VectorSearchHit:
    """Single FAISS similarity search result."""

    chunk_id: int
    score: float


@dataclass(frozen=True)
class FaissIndexMetadata:
    """JSON-only manifest stored alongside index.faiss (never pickle)."""

    owner_id: str
    embedding_model: str
    dimension: int


def _sanitize_owner_dir_name(owner_id: str) -> str:
    raw = (owner_id or "").strip()
    if not raw:
        raise AppException(
            message="Owner identifier must not be empty.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_owner",
        )
    cleaned = _SAFE_OWNER_RE.sub("_", raw)
    if not cleaned or cleaned in {".", ".."} or set(cleaned) == {"_"}:
        raise AppException(
            message="Invalid owner identifier.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_owner",
        )
    return cleaned[:64]


def get_owner_index_dir(owner_id: str) -> Path:
    """Resolve and validate the isolated FAISS directory for a specific owner."""
    faiss_root = settings.faiss_root_path
    faiss_root.mkdir(parents=True, exist_ok=True)
    owner_dir = (faiss_root / _sanitize_owner_dir_name(owner_id)).resolve()
    if not owner_dir.is_relative_to(faiss_root.resolve()) or owner_dir == faiss_root.resolve():
        raise AppException(
            message="Invalid vector index owner path.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_index_path",
        )
    owner_dir.mkdir(parents=True, exist_ok=True)
    return owner_dir


def _index_paths(owner_id: str) -> tuple[Path, Path]:
    owner_dir = get_owner_index_dir(owner_id)
    return owner_dir / "index.faiss", owner_dir / "index_meta.json"


def _normalize_vectors(vectors: Sequence[Sequence[float]]) -> np.ndarray:
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
        raise AppException(
            message="Embeddings array must be non-empty and 2-dimensional.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_embeddings",
        )
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    safe_norms = np.where(norms > 0, norms, 1.0)
    return (arr / safe_norms).astype(np.float32)


def _read_metadata(meta_path: Path) -> FaissIndexMetadata | None:
    if not meta_path.is_file():
        return None
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        return FaissIndexMetadata(
            owner_id=str(raw["owner_id"]),
            embedding_model=str(raw["embedding_model"]),
            dimension=int(raw["dimension"]),
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise AppException(
            message="FAISS metadata manifest is corrupted or unreadable.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="corrupted_index_metadata",
        ) from exc


def _write_index_atomically(
    index_path: Path,
    meta_path: Path,
    index: faiss.Index,
    metadata: FaissIndexMetadata,
) -> None:
    tmp_index = index_path.with_suffix(".faiss.tmp")
    tmp_meta = meta_path.with_suffix(".json.tmp")
    try:
        faiss.write_index(index, str(tmp_index))
        tmp_meta.write_text(
            json.dumps(
                {
                    "owner_id": metadata.owner_id,
                    "embedding_model": metadata.embedding_model,
                    "dimension": metadata.dimension,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        os.replace(tmp_index, index_path)
        os.replace(tmp_meta, meta_path)
    except OSError as exc:
        for leftover in (tmp_index, tmp_meta):
            if leftover.exists():
                leftover.unlink(missing_ok=True)
        raise AppException(
            message="Failed to persist FAISS vector index to disk.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="index_persistence_error",
        ) from exc


def load_owner_index(
    owner_id: str,
) -> tuple[faiss.Index | None, FaissIndexMetadata | None]:
    """Load an owner's FAISS index and JSON metadata without using pickle."""
    index_path, meta_path = _index_paths(owner_id)
    if not index_path.is_file():
        return None, None

    metadata = _read_metadata(meta_path)
    if metadata is None:
        raise AppException(
            message="FAISS index file exists without its JSON metadata manifest.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="missing_index_metadata",
        )

    try:
        index = faiss.read_index(str(index_path))
    except Exception as exc:
        raise AppException(
            message="Failed to load FAISS index file from disk.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="corrupted_faiss_index",
        ) from exc

    return index, metadata


def add_vectors_to_index(
    owner_id: str,
    embedding_model: str,
    chunk_ids: Sequence[int],
    embeddings: Sequence[Sequence[float]],
) -> int:
    """Create or update an owner's FAISS IndexIDMap2 index with new chunk vectors."""
    if len(chunk_ids) != len(embeddings):
        raise AppException(
            message="Chunk ID count does not match embedding vector count.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="vector_id_mismatch",
        )
    if not chunk_ids:
        return 0

    vectors = _normalize_vectors(embeddings)
    dimension = int(vectors.shape[1])
    id_array = np.asarray(chunk_ids, dtype=np.int64)

    with _get_owner_lock(owner_id):
        index_path, meta_path = _index_paths(owner_id)
        existing_index, existing_meta = load_owner_index(owner_id)

        if existing_index is None:
            base_index = faiss.IndexFlatIP(dimension)
            index = faiss.IndexIDMap2(base_index)
            metadata = FaissIndexMetadata(
                owner_id=owner_id,
                embedding_model=embedding_model,
                dimension=dimension,
            )
        else:
            assert existing_meta is not None
            if existing_meta.dimension != dimension:
                raise AppException(
                    message=(
                        f"Embedding dimension mismatch for owner '{owner_id}': "
                        f"index expects {existing_meta.dimension}, got {dimension}."
                    ),
                    status_code=status.HTTP_409_CONFLICT,
                    code="embedding_dimension_mismatch",
                )
            if existing_meta.embedding_model != embedding_model:
                raise AppException(
                    message=(
                        f"Embedding model mismatch: index uses '{existing_meta.embedding_model}', "
                        f"cannot mix '{embedding_model}' vectors in the same index."
                    ),
                    status_code=status.HTTP_409_CONFLICT,
                    code="embedding_model_mismatch",
                )
            index = existing_index
            metadata = existing_meta
            # Ensure idempotency if any ID already existed
            index.remove_ids(id_array)

        index.add_with_ids(vectors, id_array)
        _write_index_atomically(index_path, meta_path, index, metadata)
        return int(index.ntotal)


def replace_vectors_in_index(
    owner_id: str,
    embedding_model: str,
    remove_chunk_ids: Sequence[int],
    add_chunk_ids: Sequence[int],
    add_embeddings: Sequence[Sequence[float]],
) -> int:
    """Atomically replace stale vectors with new embeddings in one FAISS disk swap.

    If vector validation or disk write fails, the previous on-disk index remains intact.
    """
    if len(add_chunk_ids) != len(add_embeddings):
        raise AppException(
            message="Chunk ID count does not match embedding vector count.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="vector_id_mismatch",
        )
    if not add_chunk_ids and not remove_chunk_ids:
        return 0

    vectors = _normalize_vectors(add_embeddings) if add_chunk_ids else None
    dimension = int(vectors.shape[1]) if vectors is not None else None

    with _get_owner_lock(owner_id):
        index_path, meta_path = _index_paths(owner_id)
        existing_index, existing_meta = load_owner_index(owner_id)

        if existing_index is None:
            if vectors is None or dimension is None:
                return 0
            index = faiss.IndexIDMap2(faiss.IndexFlatIP(dimension))
            metadata = FaissIndexMetadata(
                owner_id=owner_id,
                embedding_model=embedding_model,
                dimension=dimension,
            )
        else:
            assert existing_meta is not None
            if dimension is not None and existing_meta.dimension != dimension:
                raise AppException(
                    message=(
                        f"Embedding dimension mismatch for owner '{owner_id}': "
                        f"index expects {existing_meta.dimension}, got {dimension}."
                    ),
                    status_code=status.HTTP_409_CONFLICT,
                    code="embedding_dimension_mismatch",
                )
            if add_chunk_ids and existing_meta.embedding_model != embedding_model:
                raise AppException(
                    message=(
                        f"Embedding model mismatch: index uses '{existing_meta.embedding_model}', "
                        f"cannot mix '{embedding_model}' vectors in the same index."
                    ),
                    status_code=status.HTTP_409_CONFLICT,
                    code="embedding_model_mismatch",
                )
            index = existing_index
            metadata = existing_meta

        ids_to_remove = list(dict.fromkeys([int(cid) for cid in remove_chunk_ids] + [int(cid) for cid in add_chunk_ids]))
        if ids_to_remove:
            index.remove_ids(np.asarray(ids_to_remove, dtype=np.int64))
        if vectors is not None and add_chunk_ids:
            index.add_with_ids(vectors, np.asarray(add_chunk_ids, dtype=np.int64))

        _write_index_atomically(index_path, meta_path, index, metadata)
        return int(index.ntotal)


def remove_vectors_from_index(
    owner_id: str,
    chunk_ids: Sequence[int],
) -> int:
    """Remove deleted document chunk vectors from the owner's FAISS index."""
    if not chunk_ids:
        return 0

    with _get_owner_lock(owner_id):
        index_path, meta_path = _index_paths(owner_id)
        index, metadata = load_owner_index(owner_id)
        if index is None or metadata is None:
            return 0

        id_array = np.asarray(chunk_ids, dtype=np.int64)
        removed_count = int(index.remove_ids(id_array))
        _write_index_atomically(index_path, meta_path, index, metadata)
        return removed_count


def reconstruct_vectors_by_ids(
    owner_id: str,
    chunk_ids: Sequence[int],
) -> dict[int, list[float]]:
    """Reconstruct stored embeddings by chunk ID so identical text avoids re-embedding."""
    if not chunk_ids:
        return {}
    with _get_owner_lock(owner_id):
        index, _meta = load_owner_index(owner_id)
        if index is None or index.ntotal == 0:
            return {}

        reconstructed: dict[int, list[float]] = {}
        for cid in chunk_ids:
            try:
                vec = index.reconstruct(int(cid))
                reconstructed[int(cid)] = vec.tolist()
            except RuntimeError:
                continue
        return reconstructed


def search_owner_index(
    owner_id: str,
    query_embedding: Sequence[float],
    top_k: int = 5,
    allowed_chunk_ids: set[int] | None = None,
    expected_embedding_model: str | None = None,
) -> list[VectorSearchHit]:
    """Query an owner's FAISS index and return top-k matching chunk IDs and cosine scores."""
    with _get_owner_lock(owner_id):
        index, metadata = load_owner_index(owner_id)
        if index is None or metadata is None or index.ntotal == 0:
            return []

        if expected_embedding_model and metadata.embedding_model != expected_embedding_model:
            raise AppException(
                message=(
                    f"Index uses '{metadata.embedding_model}', which does not match "
                    f"configured query model '{expected_embedding_model}'."
                ),
                status_code=status.HTTP_409_CONFLICT,
                code="embedding_model_mismatch",
            )

        query_arr = _normalize_vectors([query_embedding])
        if int(query_arr.shape[1]) != metadata.dimension:
            raise AppException(
                message=(
                    f"Query embedding dimension {query_arr.shape[1]} does not match "
                    f"index dimension {metadata.dimension}."
                ),
                status_code=status.HTTP_409_CONFLICT,
                code="embedding_dimension_mismatch",
            )

        if allowed_chunk_ids is not None and len(allowed_chunk_ids) == 0:
            return []

        fetch_k = (
            min(int(index.ntotal), max(top_k * 5, 50))
            if allowed_chunk_ids is not None
            else min(int(index.ntotal), top_k)
        )
        scores, ids = index.search(query_arr, fetch_k)

        hits: list[VectorSearchHit] = []
        for raw_score, raw_id in zip(scores[0], ids[0]):
            chunk_id = int(raw_id)
            if chunk_id < 0:
                continue
            if allowed_chunk_ids is not None and chunk_id not in allowed_chunk_ids:
                continue
            hits.append(VectorSearchHit(chunk_id=chunk_id, score=float(raw_score)))
            if len(hits) >= top_k:
                break

        return hits
