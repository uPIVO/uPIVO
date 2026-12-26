"""Интеграционные и негативные тесты расширенного POST /api/auth/register (US1)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.onboarding import get_task_dispatcher
from app.db.session import get_db
from app.main import app
from app.models.enums import SourceType
from app.services.source_verification import (
    ResolvedSourceIdentity,
    SourceRateLimitError,
    SourceVerificationNotFoundError,
    SourceVerificationUnavailableError,
)

EMAIL = "deferred@example.com"
PASSWORD = "StrongPassword123"

_TABLES = (
    "CREATE TABLE users ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, "
    "password_hash TEXT, is_guest BOOLEAN NOT NULL DEFAULT 0, "
    "last_active_at DATETIME, guest_client_key_hash VARCHAR(64) UNIQUE, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME, "
    "CONSTRAINT ck_users_guest_credentials CHECK ("
    "(is_guest = 1 AND email IS NULL AND password_hash IS NULL "
    "AND last_active_at IS NOT NULL) OR "
    "(is_guest = 0 AND email IS NOT NULL AND password_hash IS NOT NULL "
    "AND guest_client_key_hash IS NULL)))",
    "CREATE TABLE sources ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, "
    "name TEXT NOT NULL, canonical_url TEXT NOT NULL, external_id TEXT, "
    "last_synced_at DATETIME, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE user_sources ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
    "source_id INTEGER NOT NULL, enabled BOOLEAN NOT NULL DEFAULT 1, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, UNIQUE (user_id, source_id))",
    "CREATE TABLE user_interests ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
    "text TEXT NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME, "
    "CONSTRAINT ck_user_interests_text_not_blank CHECK (length(trim(text)) > 0))",
    "CREATE UNIQUE INDEX uq_user_interests_user_text_lower "
    "ON user_interests (user_id, lower(trim(text)))",
    "CREATE TABLE user_initial_runs ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL UNIQUE, "
    "status VARCHAR(32) NOT NULL, generation INTEGER NOT NULL DEFAULT 1, "
    "manual_retry_count INTEGER NOT NULL DEFAULT 0, "
    "lock_retry_count INTEGER NOT NULL DEFAULT 0, "
    "sources_total INTEGER NOT NULL DEFAULT 0, "
    "sources_processed INTEGER NOT NULL DEFAULT 0, "
    "sources_failed INTEGER NOT NULL DEFAULT 0, "
    "items_collected INTEGER NOT NULL DEFAULT 0, "
    "items_analyzed INTEGER NOT NULL DEFAULT 0, "
    "items_reused INTEGER NOT NULL DEFAULT 0, "
    "reason_code VARCHAR(64), task_id VARCHAR(128), "
    "queued_at DATETIME, started_at DATETIME, completed_at DATETIME, "
    "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)",
)


def _fake_verify_source(parsed, *, actor):
    if parsed.platform is SourceType.TELEGRAM:
        slug = parsed.canonical_url.rstrip("/").rsplit("/", 1)[-1]
        return ResolvedSourceIdentity(
            platform=SourceType.TELEGRAM,
            canonical_url=f"https://t.me/{slug}",
            external_id=slug,
            name=f"Channel {slug}",
        )
    return ResolvedSourceIdentity(
        platform=parsed.platform,
        canonical_url=parsed.canonical_url,
        external_id=parsed.external_id or "ext-1",
        name=parsed.default_name,
    )


@pytest.fixture
def register_api(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    with engine.begin() as connection:
        for stmt in _TABLES:
            connection.execute(text(stmt))
    factory = sessionmaker(bind=engine)
    dispatched: list[tuple[int, int]] = []

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    def fake_dispatcher(user_id: int, generation: int) -> str:
        dispatched.append((user_id, generation))
        return f"task-{user_id}-{generation}"

    monkeypatch.setattr("app.services.auth.verify_and_resolve_source", _fake_verify_source)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_task_dispatcher] = lambda: fake_dispatcher
    try:
        with TestClient(app) as client:
            yield client, factory, dispatched
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _count(factory, table: str) -> int:
    with factory() as session:
        return int(session.scalar(text(f"SELECT count(*) FROM {table}")) or 0)


def test_register_atomic_onboarding_creates_user_sources_interests_and_sets_cookie(register_api):
    client, factory, dispatched = register_api

    response = client.post(
        "/api/auth/register",
        json={
            "email": EMAIL,
            "password": PASSWORD,
            "sources": [
                {"type": "telegram", "url": "https://t.me/channel_one", "name": "Канал 1"},
                {"type": "telegram", "url": "https://t.me/channel_one", "name": "Дубль"},
                {"type": "habr", "url": "https://habr.com/ru/hubs/python/articles/"},
            ],
            "interests": [
                {"text": "Искусственный интеллект"},
                {"text": "  искусственный интеллект  "},
                {"text": "Python"},
            ],
            "complete_onboarding": True,
        },
    )

    assert response.status_code == 201
    assert "set-cookie" in response.headers
    assert "HttpOnly" in response.headers["set-cookie"]

    body = response.json()
    assert body["email"] == EMAIL
    assert body["is_guest"] is False
    assert body["token"]
    assert body["token_type"] == "bearer"
    assert body["initial_run"]["status"] == "queued"
    assert body["initial_run"]["is_active"] is True
    assert body["initial_run"]["sources_total"] == 2
    assert body["initial_run"]["can_retry"] is False

    assert dispatched == [(body["id"], 1)]
    assert _count(factory, "users") == 1
    assert _count(factory, "sources") == 2
    assert _count(factory, "user_sources") == 2
    assert _count(factory, "user_interests") == 2
    assert _count(factory, "user_initial_runs") == 1

    # Cookie работает сразу после регистрации.
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user_id"] == body["id"]
    assert me.json()["email"] == EMAIL


def test_register_duplicate_email_rolls_back_all_entities(register_api):
    client, factory, dispatched = register_api
    first = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert first.status_code == 201

    dup = client.post(
        "/api/auth/register",
        json={
            "email": "Deferred@Example.com",
            "password": "AnotherPassword123",
            "sources": [{"type": "telegram", "url": "https://t.me/channel_one"}],
            "interests": [{"text": "ИИ"}],
            "complete_onboarding": True,
        },
    )

    assert dup.status_code == 409
    assert dup.json() == {"detail": "Email already registered"}
    assert "set-cookie" not in dup.headers
    assert dispatched == []
    assert _count(factory, "users") == 1
    assert _count(factory, "sources") == 0
    assert _count(factory, "user_sources") == 0
    assert _count(factory, "user_interests") == 0
    assert _count(factory, "user_initial_runs") == 0


def test_register_invalid_source_or_ssrf_returns_422_without_creating_user(
    register_api, monkeypatch: pytest.MonkeyPatch
):
    client, factory, dispatched = register_api

    def reject_source(_parsed, *, actor):
        raise SourceVerificationNotFoundError("Источник не найден или заблокирован")

    monkeypatch.setattr("app.services.auth.verify_and_resolve_source", reject_source)

    resp = client.post(
        "/api/auth/register",
        json={
            "email": EMAIL,
            "password": PASSWORD,
            "sources": [{"type": "telegram", "url": "https://t.me/nonexistent_channel"}],
            "interests": [{"text": "ИИ"}],
            "complete_onboarding": True,
        },
    )

    assert resp.status_code == 422
    assert "set-cookie" not in resp.headers
    assert dispatched == []
    assert _count(factory, "users") == 0
    assert _count(factory, "sources") == 0
    assert _count(factory, "user_sources") == 0
    assert _count(factory, "user_interests") == 0


def test_register_invalid_interest_returns_422_without_creating_user(register_api):
    client, factory, dispatched = register_api

    resp = client.post(
        "/api/auth/register",
        json={
            "email": EMAIL,
            "password": PASSWORD,
            "sources": [{"type": "telegram", "url": "https://t.me/channel_one"}],
            "interests": [{"text": "   "}],
            "complete_onboarding": True,
        },
    )

    assert resp.status_code == 422
    assert "set-cookie" not in resp.headers
    assert dispatched == []
    assert _count(factory, "users") == 0
    assert _count(factory, "user_sources") == 0
    assert _count(factory, "user_interests") == 0


def test_register_db_error_mid_transaction_rolls_back_user_atomically(
    register_api, monkeypatch: pytest.MonkeyPatch
):
    _client, factory, dispatched = register_api

    def boom(*_args, **_kwargs):
        raise RuntimeError("Искусственный сбой БД после flush пользователя")

    monkeypatch.setattr("app.services.auth._get_or_create_source", boom)

    with TestClient(app, raise_server_exceptions=False) as safe_client:
        resp = safe_client.post(
            "/api/auth/register",
            json={
                "email": EMAIL,
                "password": PASSWORD,
                "sources": [{"type": "telegram", "url": "https://t.me/channel_one"}],
                "interests": [{"text": "ИИ"}],
                "complete_onboarding": True,
            },
        )

    assert resp.status_code == 500
    assert dispatched == []
    # Критический инвариант: осиротевшего User в БД быть не должно.
    assert _count(factory, "users") == 0
    assert _count(factory, "sources") == 0
    assert _count(factory, "user_sources") == 0
    assert _count(factory, "user_interests") == 0


def test_register_rate_limit_429_and_unavailable_503_before_db_transaction(
    register_api, monkeypatch: pytest.MonkeyPatch
):
    client, factory, _dispatched = register_api

    def rate_limited(_parsed, *, actor):
        raise SourceRateLimitError(retry_after_seconds=42)

    monkeypatch.setattr("app.services.auth.verify_and_resolve_source", rate_limited)
    resp_429 = client.post(
        "/api/auth/register",
        json={
            "email": EMAIL,
            "password": PASSWORD,
            "sources": [{"type": "telegram", "url": "https://t.me/channel_one"}],
            "complete_onboarding": True,
        },
    )
    assert resp_429.status_code == 429
    assert resp_429.headers["Retry-After"] == "42"
    assert _count(factory, "users") == 0

    def unavailable(_parsed, *, actor):
        raise SourceVerificationUnavailableError("Внешний сервис проверки недоступен")

    monkeypatch.setattr("app.services.auth.verify_and_resolve_source", unavailable)
    resp_503 = client.post(
        "/api/auth/register",
        json={
            "email": EMAIL,
            "password": PASSWORD,
            "sources": [{"type": "telegram", "url": "https://t.me/channel_one"}],
            "complete_onboarding": True,
        },
    )
    assert resp_503.status_code == 503
    assert _count(factory, "users") == 0


def test_register_dispatch_failure_still_returns_201_with_cookie_and_can_retry(register_api):
    client, factory, _dispatched = register_api

    def failing_dispatcher(_user_id: int, _generation: int) -> str:
        raise ConnectionError("Celery broker unavailable")

    app.dependency_overrides[get_task_dispatcher] = lambda: failing_dispatcher

    resp = client.post(
        "/api/auth/register",
        json={
            "email": EMAIL,
            "password": PASSWORD,
            "sources": [{"type": "telegram", "url": "https://t.me/channel_one"}],
            "interests": [{"text": "ИИ"}],
            "complete_onboarding": True,
        },
    )

    assert resp.status_code == 201
    assert "set-cookie" in resp.headers
    body = resp.json()
    assert body["token"]
    assert body["initial_run"]["status"] == "failed"
    assert body["initial_run"]["reason_code"] == "dispatch_failed"
    assert body["initial_run"]["can_retry"] is True
    assert _count(factory, "users") == 1
    assert _count(factory, "user_sources") == 1
    assert _count(factory, "user_interests") == 1


def test_register_backward_compatible_without_complete_onboarding(register_api):
    client, factory, dispatched = register_api

    resp = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})

    assert resp.status_code == 201
    assert "set-cookie" not in resp.headers
    body = resp.json()
    assert body["email"] == EMAIL
    assert body["token"] is None
    assert body["initial_run"] is None
    assert body["is_guest"] is False
    assert dispatched == []
    assert _count(factory, "users") == 1
    assert _count(factory, "user_initial_runs") == 0


def test_register_exceeding_source_quota_returns_409_without_creating_user(
    register_api, monkeypatch: pytest.MonkeyPatch
):
    from app.core.config import get_settings

    client, factory, dispatched = register_api
    monkeypatch.setenv("MAX_ACTIVE_SOURCES_PER_USER", "2")
    get_settings.cache_clear()

    resp = client.post(
        "/api/auth/register",
        json={
            "email": EMAIL,
            "password": PASSWORD,
            "sources": [
                {"type": "telegram", "url": "https://t.me/channel_1"},
                {"type": "telegram", "url": "https://t.me/channel_2"},
                {"type": "telegram", "url": "https://t.me/channel_3"},
            ],
            "complete_onboarding": True,
        },
    )

    assert resp.status_code == 409
    assert resp.json()["code"] == "SOURCE_QUOTA_EXCEEDED"
    assert "set-cookie" not in resp.headers
    assert dispatched == []
    assert _count(factory, "users") == 0
    assert _count(factory, "sources") == 0
    assert _count(factory, "user_sources") == 0
