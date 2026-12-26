"""API-тесты роутера /api/source-discovery."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.tokens import issue_token
from app.core.config import get_settings
from app.core.rate_limit import reset_in_memory_rate_limits
from app.db.session import get_db
from app.main import app
from app.models.enums import SourceType
from app.services.source_discovery.base import DiscoverySearchResult
from app.services.source_discovery.catalog import RawCatalogEntry
from app.services.source_discovery.telegram_provider import TelegramFolderImportResult


@pytest.fixture
def discovery_api(monkeypatch):
    reset_in_memory_rate_limits()
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT, password_hash TEXT, "
                "is_guest BOOLEAN NOT NULL DEFAULT 0, last_active_at DATETIME, "
                "guest_client_key_hash VARCHAR(64) UNIQUE, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE sources ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, name TEXT NOT NULL, "
                "canonical_url TEXT NOT NULL, external_id TEXT, last_synced_at DATETIME, "
                "created_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_sources ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                "source_id INTEGER NOT NULL, enabled BOOLEAN NOT NULL, created_at DATETIME, "
                "UNIQUE (user_id, source_id))"
            )
        )
        conn.execute(
            text("INSERT INTO users (id, email, is_guest) VALUES (1, 'a@example.com', 0)")
        )
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url, external_id) "
                "VALUES (10, 'habr', 'Python', 'https://habr.com/ru/rss/hubs/python/articles/', "
                "'habr:hub:python')"
            )
        )
        conn.execute(
            text("INSERT INTO user_sources (user_id, source_id, enabled) VALUES (1, 10, 1)")
        )

    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        token = issue_token(
            user_id=1,
            secret=get_settings().auth_token_secret.get_secret_value(),
            ttl_seconds=3600,
        )
        yield client, {"Authorization": f"Bearer {token}"}
    finally:
        app.dependency_overrides.clear()
        reset_in_memory_rate_limits()


def test_catalog_public_hides_user_state(discovery_api) -> None:
    client, _headers = discovery_api
    resp = client.get("/api/source-discovery/catalog", params={"platform": "habr"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["platform"] == "habr"
    assert len(data["items"]) >= 15
    assert all(item["already_added"] is False for item in data["items"])
    assert all(item["existing_source_id"] is None for item in data["items"])
    assert all(item["candidate_token"] for item in data["items"])


def test_catalog_authenticated_marks_already_added(discovery_api) -> None:
    client, headers = discovery_api
    resp = client.get(
        "/api/source-discovery/catalog",
        params={"platform": "habr", "category": "dev"},
        headers=headers,
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    python_item = next(item for item in items if item["external_id"] == "habr:hub:python")
    assert python_item["already_added"] is True
    assert python_item["existing_source_id"] == 10


def test_search_rate_limit_guest_returns_429(discovery_api, monkeypatch) -> None:
    client, _headers = discovery_api

    class _FakeProvider:
        platform = SourceType.HABR

        async def search(
            self,
            _query: str,
            *,
            limit: int = 15,
            actor=None,
        ) -> DiscoverySearchResult:
            _ = actor
            return DiscoverySearchResult(
                items=[
                    RawCatalogEntry(
                        platform=SourceType.HABR,
                        external_id="hubs:python",
                        canonical_url="https://habr.com/ru/rss/hubs/python/articles/",
                        title="Python",
                        subtitle="Хаб · Habr",
                        category="dev",
                        subscribers_count=100,
                    )
                ][:limit]
            )

    from app.core.rate_limit import RateLimitResult

    counters: dict[str, int] = {}

    def _fake_check_rate_limit(key: str, *, limit: int, window_seconds: int = 60):
        count = counters.get(key, 0) + 1
        counters[key] = count
        allowed = count <= limit
        return RateLimitResult(
            allowed=allowed,
            retry_after_seconds=0 if allowed else window_seconds,
            count=count,
        )

    monkeypatch.setattr(
        "app.services.source_discovery.base.check_rate_limit",
        _fake_check_rate_limit,
    )
    monkeypatch.setattr(
        "app.services.source_discovery.service.build_default_providers",
        lambda _s=None: {SourceType.HABR: _FakeProvider()},
    )
    for _ in range(10):
        ok = client.get("/api/source-discovery/search", params={"platform": "habr", "q": "py"})
        assert ok.status_code == 200
    limited = client.get("/api/source-discovery/search", params={"platform": "habr", "q": "py"})
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1


def test_catalog_rate_limit_guest_returns_429(discovery_api, monkeypatch) -> None:
    """Регрессионный тест VULN-001: GET /catalog обязан лимитировать запросы (429 + Retry-After)."""
    from app.core.rate_limit import RateLimitResult

    client, _headers = discovery_api
    counters: dict[str, int] = {}

    def _fake_check_rate_limit(key: str, *, limit: int, window_seconds: int = 60):
        count = counters.get(key, 0) + 1
        counters[key] = count
        allowed = count <= limit
        return RateLimitResult(
            allowed=allowed,
            retry_after_seconds=0 if allowed else window_seconds,
            count=count,
        )

    monkeypatch.setattr(
        "app.services.source_discovery.base.check_rate_limit",
        _fake_check_rate_limit,
    )
    for _ in range(30):
        ok = client.get("/api/source-discovery/catalog", params={"platform": "habr"})
        assert ok.status_code == 200
    limited = client.get("/api/source-discovery/catalog", params={"platform": "habr"})
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1


def test_telegram_folder_requires_auth_and_works_when_authenticated(
    discovery_api, monkeypatch
) -> None:
    client, headers = discovery_api
    unauth = client.post(
        "/api/source-discovery/telegram/folder",
        json={"url": "https://t.me/addlist/techpack"},
    )
    assert unauth.status_code == 401

    async def _fake_import(self, _url: str) -> TelegramFolderImportResult:
        return TelegramFolderImportResult(
            folder_title="Tech Pack",
            items=[
                RawCatalogEntry(
                    platform=SourceType.TELEGRAM,
                    external_id="durov",
                    canonical_url="https://t.me/durov",
                    title="Durov's Channel",
                    subtitle="@durov",
                    category=None,
                    subscribers_count=1000,
                )
            ],
            skipped_non_channel_count=2,
        )

    monkeypatch.setattr(
        "app.services.source_discovery.telegram_provider.TelegramDiscoveryProvider."
        "import_telegram_folder",
        _fake_import,
    )
    resp = client.post(
        "/api/source-discovery/telegram/folder",
        json={"url": "https://t.me/addlist/techpack"},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["folder_title"] == "Tech Pack"
    assert data["skipped_non_channel_count"] == 2
    assert len(data["candidates"]) == 1
    assert data["candidates"][0]["external_id"] == "durov"
    assert data["candidates"][0]["candidate_token"]


def test_telegram_folder_blocks_guest_user_with_403(discovery_api, monkeypatch) -> None:
    """Регрессия HIGH #1: live-гость (is_guest=True) получает 403 GUEST_NOT_ALLOWED."""
    client, _headers = discovery_api

    from app.db.session import get_db as _get_db

    db_gen = app.dependency_overrides[_get_db]()
    db = next(db_gen)
    try:
        db.execute(text("INSERT INTO users (id, email, is_guest) VALUES (2, NULL, 1)"))
        db.commit()
    finally:
        db.close()

    guest_token = issue_token(
        user_id=2,
        secret=get_settings().auth_token_secret.get_secret_value(),
        ttl_seconds=3600,
    )
    called = False

    async def _should_not_run(self, _url: str) -> TelegramFolderImportResult:
        nonlocal called
        called = True
        raise AssertionError("import_telegram_folder не должен вызываться для гостя")

    monkeypatch.setattr(
        "app.services.source_discovery.telegram_provider.TelegramDiscoveryProvider."
        "import_telegram_folder",
        _should_not_run,
    )
    resp = client.post(
        "/api/source-discovery/telegram/folder",
        json={"url": "https://t.me/addlist/techpack"},
        headers={"Authorization": f"Bearer {guest_token}"},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "GUEST_NOT_ALLOWED"
    assert called is False
