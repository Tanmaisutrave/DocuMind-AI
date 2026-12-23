"""Explicit administrative script to transfer legacy owner_id='default' data to a specific user.

Legacy records created before Phase 9 authentication have owner_id='default' and
FAISS indexes under storage/faiss/default/. Rather than silently assigning them
to the first registered user, run this script intentionally after registering
your account:

    python scripts/claim_default_data.py --email you@example.com
"""

import argparse
from pathlib import Path
import shutil
import sys

# Ensure backend root is importable when executed directly
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select, update  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.database.connection import get_session_factory  # noqa: E402
from app.models.document import Document, DocumentChunk  # noqa: E402
from app.models.intelligence import (  # noqa: E402
    DocumentInsight,
    DocumentSummary,
    SuggestedQuestion,
)
from app.models.user import User  # noqa: E402
from app.services.vector_service import get_owner_index_dir  # noqa: E402


def claim_legacy_default_data(target_email: str) -> None:
    """Reassign owner_id='default' records and FAISS index safely to target_email."""
    normalized_email = target_email.strip().lower()
    session_factory = get_session_factory()
    db = session_factory()

    try:
        user = db.execute(
            select(User).where(User.email == normalized_email)
        ).scalar_one_or_none()
        if user is None:
            raise SystemExit(f"No registered user found for email '{normalized_email}'.")

        default_docs = db.execute(
            select(Document).where(Document.owner_id == "default")
        ).scalars().all()
        if not default_docs:
            print("No legacy 'default' documents found to migrate.")
            return

        default_faiss_dir = settings.faiss_root_path / "default"
        target_faiss_dir = get_owner_index_dir(user.id)
        if (
            (default_faiss_dir / "index.faiss").is_file()
            and (target_faiss_dir / "index.faiss").is_file()
        ):
            raise SystemExit(
                "Target user already has an existing FAISS index. "
                "Re-index documents after ownership transfer instead of overwriting."
            )

        for model in (Document, DocumentChunk, DocumentSummary, DocumentInsight, SuggestedQuestion):
            db.execute(
                update(model)
                .where(model.owner_id == "default")
                .values(owner_id=user.id)
            )
        db.commit()

        if (default_faiss_dir / "index.faiss").is_file():
            for name in ("index.faiss", "index_meta.json"):
                src = default_faiss_dir / name
                if src.is_file():
                    shutil.move(str(src), str(target_faiss_dir / name))

        print(
            f"Transferred {len(default_docs)} document(s) and associated FAISS index "
            f"to user {user.email} (id={user.id})."
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Claim legacy 'default' DocuMind AI data.")
    parser.add_argument("--email", required=True, help="Registered user email to receive ownership.")
    args = parser.parse_args()
    claim_legacy_default_data(args.email)
