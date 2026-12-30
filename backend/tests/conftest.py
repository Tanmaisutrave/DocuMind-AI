"""Shared pytest fixtures for DocuSense AI backend tests."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.main import create_application


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient instance."""
    app = create_application()
    with TestClient(app) as test_client:
        yield test_client
