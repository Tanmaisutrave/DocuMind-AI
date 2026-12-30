"""P1.2 security & environment hardening tests for config, cookies, CORS, Gemini, and API docs."""

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, settings
from app.database.mongo import get_mongo_database
from app.main import create_application
from app.services.auth_service import reset_login_rate_limits
from tests.mongo_test_doubles import InMemoryAsyncMongoDatabase


def _valid_deployed_kwargs(**overrides) -> dict:
    base = {
        "ENVIRONMENT": "production",
        "DEBUG": False,
        "SECRET_KEY": "fixture-secret-key-alpha-beta-gamma-0123456789",
        "MONGODB_URI": "mongodb+srv://cluster0.example.mongodb.net/",
        "GEMINI_API_KEY": "fixture-gemini-token-nonreal-012345",
        "FRONTEND_URL": "https://docusense.example.com",
    }
    base.update(overrides)
    return base


def test_p12_development_configuration_compatibility() -> None:
    """Development mode allows local defaults and localhost CORS origins."""
    dev_cfg = Settings(
        ENVIRONMENT="development",
        DEBUG=True,
        FRONTEND_URL="http://localhost:5173/",
        MONGODB_URI="",
        GEMINI_API_KEY="",
    )
    assert dev_cfg.ENVIRONMENT == "development"
    assert dev_cfg.DEBUG is True
    assert dev_cfg.FRONTEND_URL == "http://localhost:5173"
    assert "http://localhost:5173" in dev_cfg.cors_origins
    assert "http://127.0.0.1:5173" in dev_cfg.cors_origins


def test_p12_staging_rejects_debug_and_placeholder_secret_or_mongo() -> None:
    """Staging enforces DEBUG=False, strong SECRET_KEY, and valid non-placeholder MONGODB_URI."""
    with pytest.raises(ValueError, match="DEBUG must be false"):
        Settings(**_valid_deployed_kwargs(ENVIRONMENT="staging", DEBUG=True))

    bad_secrets = [
        "short-key",
        " " * 40,
        "replace_with_a_strong_random_secret_key",
        "your_super_long_secret_key_for_staging_0123",
        "changeme_secret_value_long_enough_0123456789",
        "<SECRET_KEY_VALUE_LONG_ENOUGH_0123456789>",
        "a" * 48,
    ]
    for bad in bad_secrets:
        with pytest.raises(ValueError, match="SECRET_KEY"):
            Settings(**_valid_deployed_kwargs(ENVIRONMENT="staging", SECRET_KEY=bad))

    bad_uris = [
        "",
        "mongodb+srv://<username>:<password>@cluster0.example.mongodb.net/",
        "mongodb+srv://your_mongodb_user:pass@cluster0.example.mongodb.net/",
        "mongodb://replace_with_host:27017",
        "mongodb://changeme:pass@host.example.com:27017",
    ]
    for bad_uri in bad_uris:
        with pytest.raises(ValueError, match="MONGODB_URI"):
            Settings(**_valid_deployed_kwargs(ENVIRONMENT="staging", MONGODB_URI=bad_uri))


def test_p12_staging_sets_secure_httponly_cookies_and_preserves_csrf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Staging issues Secure + HttpOnly auth cookies and enforces CSRF double-submit."""
    reset_login_rate_limits()
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    fake_mongo = InMemoryAsyncMongoDatabase()
    app = create_application()
    app.dependency_overrides[get_mongo_database] = lambda: fake_mongo

    try:
        with TestClient(app, base_url="https://testserver") as client:
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Staging User",
                    "email": "staging@example.com",
                    "password": "StagingPassword!2026",
                },
            )
            assert reg.status_code == 201

            login = client.post(
                "/api/v1/auth/login",
                json={
                    "email": "staging@example.com",
                    "password": "StagingPassword!2026",
                },
            )
            assert login.status_code == 200
            set_cookies = login.headers.get_list("set-cookie")
            auth_cookie_hdr = next(h for h in set_cookies if settings.AUTH_COOKIE_NAME in h)
            csrf_cookie_hdr = next(h for h in set_cookies if settings.CSRF_COOKIE_NAME in h)

            assert "httponly" in auth_cookie_hdr.lower()
            assert "secure" in auth_cookie_hdr.lower()
            assert "samesite=lax" in auth_cookie_hdr.lower()
            assert "secure" in csrf_cookie_hdr.lower()

            # Mutating cookie request over HTTPS without CSRF header rejected with 403
            csrf_val = login.cookies[settings.CSRF_COOKIE_NAME]
            assert client.patch("/api/v1/auth/me", json={"full_name": "No CSRF"}).status_code == 403
            assert (
                client.patch(
                    "/api/v1/auth/me",
                    json={"full_name": "With CSRF"},
                    headers={settings.CSRF_HEADER_NAME: csrf_val},
                ).status_code
                == 200
            )
    finally:
        app.dependency_overrides.clear()
        reset_login_rate_limits()


def test_p12_production_frontend_url_https_localhost_and_wildcard_validation() -> None:
    """Staging and production require strict non-wildcard non-loopback HTTPS FRONTEND_URL."""
    valid_prod = Settings(**_valid_deployed_kwargs())
    assert valid_prod.cors_origins == ["https://docusense.example.com"]
    assert "*" not in valid_prod.cors_origins

    for bad_origin in (
        "",
        "*",
        "https://*",
        "http://docusense.example.com",
        "https://localhost:5173",
        "http://localhost:5173",
        "https://127.0.0.1:5173",
        "https://[::1]:5173",
        "https://sub.localhost",
    ):
        with pytest.raises(ValueError, match="FRONTEND_URL"):
            Settings(**_valid_deployed_kwargs(FRONTEND_URL=bad_origin))
        with pytest.raises(ValueError, match="FRONTEND_URL"):
            Settings(**_valid_deployed_kwargs(ENVIRONMENT="staging", FRONTEND_URL=bad_origin))


def test_p12_gemini_placeholder_detection_and_deployed_requirement() -> None:
    """is_gemini_configured rejects empty, whitespace, and placeholder tokens cleanly."""
    for placeholder in (
        "",
        "   ",
        "your_gemini_api_key_here",
        "your_custom_key",
        "replace_with_real_api_key",
        "changeme-gemini-key",
        "<GEMINI_API_KEY>",
    ):
        dev_cfg = Settings(ENVIRONMENT="development", GEMINI_API_KEY=placeholder)
        assert dev_cfg.is_gemini_configured is False

        with pytest.raises(ValueError, match="GEMINI_API_KEY"):
            Settings(**_valid_deployed_kwargs(ENVIRONMENT="production", GEMINI_API_KEY=placeholder))

        with pytest.raises(ValueError, match="GEMINI_API_KEY"):
            Settings(**_valid_deployed_kwargs(ENVIRONMENT="staging", GEMINI_API_KEY=placeholder))


def test_p12_production_disables_docs_while_dev_and_staging_expose_docs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production (DEBUG=False) disables /docs, /redoc, /openapi.json; dev/staging retain them."""
    # Development
    dev_cfg = Settings(ENVIRONMENT="development", DEBUG=True, MONGODB_URI="")
    with TestClient(create_application(cfg=dev_cfg)) as dev_client:
        assert dev_client.get("/docs").status_code == 200
        assert dev_client.get("/redoc").status_code == 200
        assert dev_client.get("/openapi.json").status_code == 200

    # Staging (docs kept available when configured)
    staging_cfg = Settings(**_valid_deployed_kwargs(ENVIRONMENT="staging", MONGODB_URI="mongodb+srv://cluster0.example.mongodb.net/"))
    with TestClient(create_application(cfg=staging_cfg)) as staging_client:
        assert staging_client.get("/docs").status_code == 200
        assert staging_client.get("/openapi.json").status_code == 200

    # Production with DEBUG=False -> all three disabled (404)
    prod_cfg = Settings(**_valid_deployed_kwargs(ENVIRONMENT="production", DEBUG=False))
    with TestClient(create_application(cfg=prod_cfg)) as prod_client:
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/redoc").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404

    # Monkeypatched global settings path used by create_application() without args
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "DEBUG", False)
    with TestClient(create_application()) as global_prod_client:
        assert global_prod_client.get("/docs").status_code == 404
        assert global_prod_client.get("/openapi.json").status_code == 404


def test_p12_health_and_readiness_never_expose_secrets() -> None:
    """Health and readiness responses never leak SECRET_KEY, GEMINI_API_KEY, or MONGODB_URI."""
    secret_marker = "sentinel-jwt-secret-998877665544332211"
    gemini_marker = "sentinel-gemini-token-alpha-beta-112233"
    mongo_pass_marker = "sentinelMongoSecretPass99"
    cfg = Settings(
        ENVIRONMENT="development",
        DEBUG=True,
        SECRET_KEY=secret_marker,
        GEMINI_API_KEY=gemini_marker,
        MONGODB_URI=f"mongodb+srv://admin:{mongo_pass_marker}@cluster0.example.mongodb.net/",
    )

    with TestClient(create_application(cfg=cfg)) as client:
        for path in ("/health", "/api/v1/health", "/api/v1/health?probe_db=false", "/ready"):
            resp = client.get(path)
            raw_text = resp.text
            assert secret_marker not in raw_text
            assert gemini_marker not in raw_text
            assert mongo_pass_marker not in raw_text
            assert "mongodb+srv://" not in raw_text
