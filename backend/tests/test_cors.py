"""Проверка явной настройки CORSMiddleware и fail-fast защиты от wildcard '*'."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_resolved_cors_origins_defaults_by_env():
    dev_settings = Settings(app_env="development", cors_allow_origins="")
    assert dev_settings.resolved_cors_allow_origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    prod_settings = Settings(app_env="production", cors_allow_origins="")
    assert prod_settings.resolved_cors_allow_origins == []

    explicit_settings = Settings(
        app_env="production",
        cors_allow_origins=" https://app.upivo.ru , https://staging.upivo.ru ",
    )
    assert explicit_settings.resolved_cors_allow_origins == [
        "https://app.upivo.ru",
        "https://staging.upivo.ru",
    ]


@pytest.mark.parametrize("raw_origins", ["*", "https://app.upivo.ru, *"])
def test_startup_fails_fast_on_wildcard_cors_origin(raw_origins):
    settings = Settings(app_env="production", cors_allow_origins=raw_origins)
    with pytest.raises(ValueError, match=r"\*"):
        create_app(settings)


def test_cors_allows_configured_origin_with_credentials_and_blocks_others():
    cors_app = create_app(
        Settings(app_env="production", cors_allow_origins="https://app.upivo.ru")
    )
    with TestClient(cors_app) as client:
        preflight_ok = client.options(
            "/api/auth/login",
            headers={
                "Origin": "https://app.upivo.ru",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert preflight_ok.status_code == 200
        assert preflight_ok.headers["access-control-allow-origin"] == "https://app.upivo.ru"
        assert preflight_ok.headers["access-control-allow-credentials"] == "true"

        simple_ok = client.get("/health", headers={"Origin": "https://app.upivo.ru"})
        assert simple_ok.status_code == 200
        assert simple_ok.headers["access-control-allow-origin"] == "https://app.upivo.ru"
        assert simple_ok.headers["access-control-allow-credentials"] == "true"

        disallowed = client.get("/health", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in disallowed.headers

        preflight_bad = client.options(
            "/api/auth/login",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in preflight_bad.headers


def test_cors_defaults_development_vs_production():
    dev_app = create_app(Settings(app_env="development", cors_allow_origins=""))
    with TestClient(dev_app) as client:
        response = client.get("/health", headers={"Origin": "http://localhost:5173"})
        assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert response.headers["access-control-allow-credentials"] == "true"

    prod_app = create_app(Settings(app_env="production", cors_allow_origins=""))
    with TestClient(prod_app) as client:
        response = client.get("/health", headers={"Origin": "http://localhost:5173"})
        assert "access-control-allow-origin" not in response.headers
