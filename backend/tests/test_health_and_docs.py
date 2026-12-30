"""Tests for root, health, Swagger docs, CORS, and centralized error handling."""

from fastapi.testclient import TestClient

from app.core.config import Settings, settings
from app.main import create_application


def test_root_endpoint(client: TestClient) -> None:
    """Root endpoint returns service metadata and API navigation links."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["service"] == settings.APP_NAME
    assert data["docs_url"] == "/docs"
    assert data["health_url"] == "/health"
    assert data["api_v1_prefix"] == "/api/v1"


def test_health_endpoint_root(client: TestClient) -> None:
    """Root /health endpoint responds with 200 without requiring a live DB."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == settings.APP_NAME
    assert data["gemini"]["chat_model"]
    assert data["gemini"]["embedding_model"]
    assert data["mongodb"] is not None
    assert data["mongodb"]["connection_status"] in {
        "not_configured",
        "configured",
        "connected",
        "unavailable",
    }
    assert data["database_status"] == data["mongodb"]["connection_status"]


def test_health_endpoint_v1(client: TestClient) -> None:
    """Versioned /api/v1/health endpoint responds with 200."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


def test_swagger_docs_and_openapi(client: TestClient) -> None:
    """Swagger UI and OpenAPI schema endpoints are reachable."""
    docs_response = client.get("/docs")
    assert docs_response.status_code == 200
    assert "Swagger UI" in docs_response.text

    openapi_response = client.get("/openapi.json")
    assert openapi_response.status_code == 200
    schema = openapi_response.json()
    assert schema["info"]["title"] == settings.APP_NAME
    assert "/api/v1/health" in schema["paths"]

    default_app = create_application(Settings(_env_file=None, MONGODB_URI=""))
    with TestClient(default_app) as default_client:
        default_schema = default_client.get("/openapi.json").json()
        assert default_schema["info"]["title"] == "DocuSense AI"


def test_cors_headers_for_configured_frontend(client: TestClient) -> None:
    """CORS allows requests from the configured frontend origin."""
    response = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_not_found_uses_centralized_error_format(client: TestClient) -> None:
    """Unknown routes return the standardized JSON error envelope."""
    response = client.get("/api/v1/non-existent-route")
    assert response.status_code == 404
    data = response.json()
    assert data["success"] is False
    assert data["error"]["code"] == "http_error"
    assert "message" in data["error"]


def test_validation_error_uses_centralized_error_format(client: TestClient) -> None:
    """Invalid query parameters return the standardized 422 JSON error envelope."""
    response = client.get("/api/v1/health?probe_db=not_a_boolean")
    assert response.status_code == 422
    data = response.json()
    assert data["success"] is False
    assert data["error"]["code"] == "validation_error"
    assert isinstance(data["error"]["details"], list)
