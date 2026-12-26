"""HTTP API for per-user sources and thematic folders. No live PostgreSQL."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.tokens import issue_token
from app.core.config import get_settings
from app.db.session import get_db
from app.main import app

_USER_ID = re.compile(r"/api/users/(\d+)/")

CHANNEL_URL = "https://www.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw"
CHANNEL_ID = "UC_x5XG1OV2P6uZZ5FSM9Ttw"


@pytest.fixture
def api():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE users ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT, "
                "password_hash TEXT, is_guest BOOLEAN NOT NULL DEFAULT 0, "
                "last_active_at DATETIME, guest_client_key_hash VARCHAR(64) UNIQUE, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE sources ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, name TEXT NOT NULL, "
                "canonical_url TEXT NOT NULL, external_id TEXT, last_synced_at DATETIME, "
                "created_at DATETIME)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE user_sources ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                "source_id INTEGER NOT NULL, enabled BOOLEAN NOT NULL, created_at DATETIME, "
                "UNIQUE (user_id, source_id))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE feed_items ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, source_id INTEGER NOT NULL, "
                "external_id TEXT NOT NULL, title TEXT, body_text TEXT NOT NULL, "
                "original_url TEXT NOT NULL, author TEXT, published_at DATETIME, "
                "collected_at DATETIME, raw_payload TEXT, extracted_entities TEXT, "
                "content_hash TEXT, summary TEXT, importance_score REAL, "
                "processing_status TEXT NOT NULL, created_at DATETIME, updated_at DATETIME)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE folders ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                "name TEXT NOT NULL, parent_id INTEGER, "
                "created_at DATETIME, updated_at DATETIME)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE feed_item_folders ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, folder_id INTEGER NOT NULL, "
                "feed_item_id INTEGER NOT NULL, created_at DATETIME, "
                "UNIQUE (folder_id, feed_item_id))"
            )
        )
    factory = sessionmaker(bind=engine)

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            yield _AuthedClient(client), factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


class _AuthedClient:
    """Sends a bearer token for the user id in /api/users/{id}/... unless one is set."""

    def __init__(self, client: TestClient):
        self.raw = client

    def get(self, url: str, **kwargs):
        kwargs["headers"] = _with_token(url, kwargs.get("headers"))
        return self.raw.get(url, **kwargs)

    def post(self, url: str, **kwargs):
        kwargs["headers"] = _with_token(url, kwargs.get("headers"))
        return self.raw.post(url, **kwargs)

    def patch(self, url: str, **kwargs):
        kwargs["headers"] = _with_token(url, kwargs.get("headers"))
        return self.raw.patch(url, **kwargs)

    def delete(self, url: str, **kwargs):
        kwargs["headers"] = _with_token(url, kwargs.get("headers"))
        return self.raw.delete(url, **kwargs)


def _token(user_id: int) -> str:
    settings = get_settings()
    return issue_token(
        user_id=user_id,
        secret=settings.auth_token_secret.get_secret_value(),
        ttl_seconds=settings.auth_token_ttl_seconds,
    )


def _with_token(url: str, headers: dict | None) -> dict[str, str]:
    merged = dict(headers or {})
    if "Authorization" not in merged:
        match = _USER_ID.search(url)
        if match:
            merged["Authorization"] = f"Bearer {_token(int(match.group(1)))}"
    return merged


def _add_user(factory, email: str) -> int:
    with factory() as session:
        session.execute(
            text("INSERT INTO users (email, password_hash) VALUES (:email, 'local-dev-not-auth')"),
            {"email": email},
        )
        session.commit()
        return session.scalar(text("SELECT id FROM users WHERE email = :email"), {"email": email})


def _count(factory, table: str) -> int:
    with factory() as session:
        return session.scalar(text(f"SELECT count(*) FROM {table}"))


def test_user_routes_reject_missing_or_bad_token(api):
    client, factory = api
    user_id = _add_user(factory, "locked@example.com")
    sources = client.raw.get(f"/api/users/{user_id}/sources")
    topics = client.raw.post(f"/api/users/{user_id}/topics", json={"name": "AI"})
    bad = client.raw.get(
        f"/api/users/{user_id}/sources",
        headers={"Authorization": "Bearer not-a-token"},
    )
    assert sources.status_code == 401
    assert sources.json() == {"detail": "Not authenticated"}
    assert topics.status_code == 401
    assert topics.json() == {"detail": "Not authenticated"}
    assert bad.status_code == 401
    assert bad.json() == {"detail": "Not authenticated"}
    assert _count(factory, "folders") == 0


def test_token_for_another_user_is_forbidden(api):
    client, factory = api
    owner = _add_user(factory, "owner@example.com")
    other = _add_user(factory, "other@example.com")
    headers = {"Authorization": f"Bearer {_token(other)}"}
    sources = client.raw.get(f"/api/users/{owner}/sources", headers=headers)
    created = client.raw.post(
        f"/api/users/{owner}/topics",
        json={"name": "AI"},
        headers=headers,
    )
    assert sources.status_code == 403
    assert sources.json() == {"detail": "Forbidden"}
    assert created.status_code == 403
    assert created.json() == {"detail": "Forbidden"}
    assert _count(factory, "folders") == 0


def test_login_token_reads_own_sources(api):
    client, _factory = api
    registered = client.raw.post(
        "/api/auth/register",
        json={"email": "owner@example.com", "password": "correct-horse"},
    )
    user_id = registered.json()["id"]
    logged_in = client.raw.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "correct-horse"},
    )
    listing = client.raw.get(
        f"/api/users/{user_id}/sources",
        headers={"Authorization": f"Bearer {logged_in.json()['token']}"},
    )
    assert registered.status_code == 201
    assert logged_in.status_code == 200
    assert listing.status_code == 200
    assert listing.json() == []


def test_unknown_user(api):
    client, _factory = api
    listing = client.get("/api/users/999/sources")
    created = client.post("/api/users/999/topics", json={"name": "AI"})
    assert listing.status_code == 401
    assert listing.json() == {"detail": "Not authenticated"}
    assert created.status_code == 401
    assert created.json() == {"detail": "Not authenticated"}


def test_empty_lists(api):
    client, factory = api
    user_id = _add_user(factory, "empty@example.com")
    sources = client.get(f"/api/users/{user_id}/sources")
    topics = client.get(f"/api/users/{user_id}/topics")
    assert sources.status_code == 200
    assert sources.json() == []
    assert topics.status_code == 200
    assert topics.json() == []


def test_attach_source_reuses_one_global_row(api):
    client, factory = api
    first_user = _add_user(factory, "one@example.com")
    second_user = _add_user(factory, "two@example.com")
    payload = {"type": "youtube", "url": CHANNEL_URL, "name": "Google for Developers"}

    first = client.post(f"/api/users/{first_user}/sources", json=payload)
    second = client.post(f"/api/users/{second_user}/sources", json=payload)
    again = client.post(f"/api/users/{first_user}/sources", json=payload)

    assert first.status_code == 201
    assert second.status_code == 201
    assert again.status_code == 409
    source_id = first.json()["source_id"]
    assert second.json()["source_id"] == source_id
    assert first.json()["enabled"] is True
    assert first.json()["type"] == "youtube"
    assert first.json()["canonical_url"] == CHANNEL_URL
    assert first.json()["external_id"] == CHANNEL_ID
    assert first.json()["name"] == "Google for Developers"
    assert again.json() == {
        "detail": "Вы уже подписаны на этот источник",
        "code": "source_already_subscribed",
        "existing_source_id": source_id,
        "existing_enabled": True,
    }
    assert _count(factory, "sources") == 1
    assert _count(factory, "user_sources") == 2


def test_attach_disabled_duplicate_returns_409_and_patch_reenables(api):
    client, factory = api
    user_id = _add_user(factory, "disabled@example.com")
    payload = {"type": "youtube", "url": CHANNEL_URL}

    attached = client.post(f"/api/users/{user_id}/sources", json=payload)
    assert attached.status_code == 201
    source_id = attached.json()["source_id"]

    disabled = client.patch(f"/api/users/{user_id}/sources/{source_id}", json={"enabled": False})
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False

    duplicate = client.post(f"/api/users/{user_id}/sources", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json() == {
        "detail": "Этот источник уже добавлен, но отключён. Включите его повторно.",
        "code": "source_already_exists_disabled",
        "existing_source_id": source_id,
        "existing_enabled": False,
    }

    reenabled = client.patch(f"/api/users/{user_id}/sources/{source_id}", json={"enabled": True})
    assert reenabled.status_code == 200
    assert reenabled.json()["enabled"] is True
    assert _count(factory, "sources") == 1
    assert _count(factory, "user_sources") == 1


def test_disable_source_keeps_the_global_row(api):
    client, factory = api
    user_id = _add_user(factory, "one@example.com")
    other_user = _add_user(factory, "two@example.com")
    payload = {"type": "youtube", "url": CHANNEL_URL, "name": "Google for Developers"}
    attached = client.post(f"/api/users/{user_id}/sources", json=payload)
    client.post(f"/api/users/{other_user}/sources", json=payload)
    source_id = attached.json()["source_id"]

    disabled = client.patch(f"/api/users/{user_id}/sources/{source_id}", json={"enabled": False})
    listing = client.get(f"/api/users/{user_id}/sources")
    other = client.get(f"/api/users/{other_user}/sources")

    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert disabled.json()["source_id"] == source_id
    assert listing.json()[0]["enabled"] is False
    assert other.json()[0]["enabled"] is True
    assert _count(factory, "sources") == 1
    assert _count(factory, "user_sources") == 2


def test_telegram_attach_canonicalizes_aliases_and_rejects_unrelated_urls(api, monkeypatch):
    import httpx

    from app.core.safe_http import SafeFetchResult

    monkeypatch.setattr("app.services.source_verification._read_cache", lambda _key: None)
    monkeypatch.setattr(
        "app.services.source_verification._write_cache", lambda _k, _v, **_kw: None
    )
    monkeypatch.setattr(
        "app.services.source_verification._enforce_verify_rate_limit",
        lambda _a: None,
    )
    monkeypatch.setattr(
        "app.services.source_verification.safe_fetch_bounded",
        lambda url, **_kwargs: SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"content-type": "text/html; charset=utf-8"}),
            body=(
                b'<html><body><div class="tgme_page_wrap">'
                b'<div class="tgme_page_title">@examplechannel</div>'
                b'<div class="tgme_page_extra">1 200 subscribers</div>'
                b"</div></body></html>"
            ),
        ),
    )

    client, factory = api
    user_id = _add_user(factory, "telegram@example.com")
    first = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "telegram", "url": "https://www.t.me/ExampleChannel"},
    )
    again = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "telegram", "url": "https://t.me/examplechannel"},
    )
    at_alias = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "telegram", "url": "@ExampleChannel"},
    )
    post_alias = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "telegram", "url": "https://t.me/examplechannel/123?single"},
    )
    private_ch = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "telegram", "url": "https://t.me/c/1234567890/42"},
    )
    private_dup = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "telegram", "url": "-1001234567890"},
    )
    invalid = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "telegram", "url": "https://example.com/examplechannel"},
    )
    assert first.status_code == 201
    source_id = first.json()["source_id"]
    assert first.json()["canonical_url"] == "https://t.me/examplechannel"
    assert first.json()["external_id"] is None
    assert first.json()["name"] == "@examplechannel"
    for dup in (again, at_alias, post_alias):
        assert dup.status_code == 409
        assert dup.json() == {
            "detail": "Вы уже подписаны на этот источник",
            "code": "source_already_subscribed",
            "existing_source_id": source_id,
            "existing_enabled": True,
        }
    assert private_ch.status_code == 201
    assert private_ch.json()["canonical_url"] == "-1001234567890"
    assert private_ch.json()["external_id"] is None
    assert private_ch.json()["name"] == "-1001234567890"
    assert private_dup.status_code == 409
    assert private_dup.json()["existing_source_id"] == private_ch.json()["source_id"]
    assert invalid.status_code == 422
    assert _count(factory, "sources") == 2


def test_attach_platform_mismatch_and_multifeed_sources(api, monkeypatch):
    import httpx

    from app.core.safe_http import SafeFetchResult

    monkeypatch.setattr("app.services.source_verification._read_cache", lambda _key: None)
    monkeypatch.setattr("app.services.source_verification._write_cache", lambda _k, _v: None)
    monkeypatch.setattr(
        "app.services.source_verification._enforce_verify_rate_limit",
        lambda _a: None,
    )

    def _fake_fetch(url: str, **_kwargs):
        if "youtube.com/@veritasium" in url:
            body = (
                f'<html><head><meta property="og:title" content="Veritasium - YouTube">'
                f'<link rel="canonical" href="{CHANNEL_URL}"></head></html>'
            ).encode()
            return SafeFetchResult(
                status_code=200,
                final_url=url,
                headers=httpx.Headers({"content-type": "text/html; charset=utf-8"}),
                body=body,
            )
        rss_xml = (
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f"<rss><channel><title>Хабр / {url.split('/')[-3]}</title></channel></rss>"
        ).encode()
        return SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"content-type": "application/rss+xml; charset=utf-8"}),
            body=rss_xml,
        )

    monkeypatch.setattr("app.services.source_verification.safe_fetch_bounded", _fake_fetch)

    client, factory = api
    user_id = _add_user(factory, "multi@example.com")

    mismatch = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "habr", "url": "https://t.me/durov"},
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["detail"] == "Ссылка не соответствует выбранной платформе."

    # Reddit shorthand + aliases
    r1 = client.post(f"/api/users/{user_id}/sources", json={"type": "reddit", "url": "r/Python"})
    assert r1.status_code == 201
    assert r1.json()["canonical_url"] == "https://www.reddit.com/r/python/"
    r_dup = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "reddit", "url": "https://old.reddit.com/r/python/comments/abc123/post/"},
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["code"] == "source_already_subscribed"
    assert r_dup.json()["existing_source_id"] == r1.json()["source_id"]

    # Habr 5 feed kinds
    habr_inputs = [
        ("https://habr.com/ru/articles/", "habr:articles"),
        ("habr.com/en/hubs/python/top/daily/", "habr:hub:python"),
        ("https://habr.com/ru/users/someauthor/", "habr:user:someauthor"),
        ("https://habr.com/ru/companies/yandex/blog/", "habr:company:yandex"),
        ("https://habr.com/ru/flows/develop/articles/", "habr:flow:develop"),
    ]
    for raw_url, expected_ext in habr_inputs:
        resp = client.post(f"/api/users/{user_id}/sources", json={"type": "habr", "url": raw_url})
        assert resp.status_code == 201, f"{raw_url}: {resp.status_code} {resp.text}"
        assert resp.json()["external_id"] == expected_ext

    # YouTube @handle resolved to UC...
    yt = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "youtube", "url": "https://www.youtube.com/@veritasium/videos"},
    )
    assert yt.status_code == 201
    assert yt.json()["external_id"] == CHANNEL_ID
    assert yt.json()["canonical_url"] == CHANNEL_URL
    assert yt.json()["name"] == "Veritasium"
    assert _count(factory, "sources") == 7


def test_source_endpoints_map_429_and_503_errors(api, monkeypatch):
    from app.services.source_verification import (
        SANITIZED_503_MESSAGE,
        SourceRateLimitError,
        SourceVerificationUnavailableError,
    )

    client, factory = api
    user_id = _add_user(factory, "errors@example.com")
    headers = {"Authorization": f"Bearer {_token(user_id)}"}

    # Seed one source to test PATCH
    attached = client.post(f"/api/users/{user_id}/sources", json={"type": "reddit", "url": "r/go"})
    assert attached.status_code == 201
    source_id = attached.json()["source_id"]

    monkeypatch.setattr(
        "app.services.user_sources.verify_and_resolve_source",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(SourceRateLimitError(42)),
    )
    for resp in (
        client.raw.post(
            "/api/sources/preview",
            headers=headers,
            json={"url": "https://habr.com/ru/hubs/python/"},
        ),
        client.post(
            f"/api/users/{user_id}/sources",
            json={"type": "habr", "url": "https://habr.com/ru/hubs/python/"},
        ),
        client.patch(
            f"/api/users/{user_id}/sources/{source_id}",
            json={"url": "https://habr.com/ru/hubs/python/"},
        ),
    ):
        assert resp.status_code == 429
        assert resp.headers["Retry-After"] == "42"
        assert resp.json() == {
            "detail": "Слишком много проверок источников. Попробуйте снова через 42 сек.",
            "retry_after_seconds": 42,
        }

    monkeypatch.setattr(
        "app.services.user_sources.verify_and_resolve_source",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            SourceVerificationUnavailableError(SANITIZED_503_MESSAGE)
        ),
    )
    for resp in (
        client.raw.post(
            "/api/sources/preview",
            headers=headers,
            json={"url": "https://habr.com/ru/hubs/python/"},
        ),
        client.post(
            f"/api/users/{user_id}/sources",
            json={"type": "habr", "url": "https://habr.com/ru/hubs/python/"},
        ),
        client.patch(
            f"/api/users/{user_id}/sources/{source_id}",
            json={"url": "https://habr.com/ru/hubs/python/"},
        ),
    ):
        assert resp.status_code == 503
        assert resp.json() == {"detail": SANITIZED_503_MESSAGE}


def test_reddit_attach_rejects_unrelated_site_url(api):
    client, factory = api
    user_id = _add_user(factory, "reddit@example.com")
    response = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "reddit", "url": "https://example.com/r/python"},
    )
    assert response.status_code == 422
    assert client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "reddit", "url": "example.com/r/python"},
    ).status_code == 422
    assert _count(factory, "sources") == 0


def test_unlink_removes_only_one_user_relation(api):
    client, factory = api
    one = _add_user(factory, "unlink-one@example.com")
    two = _add_user(factory, "unlink-two@example.com")
    payload = {"type": "youtube", "url": CHANNEL_URL}
    source_id = client.post(f"/api/users/{one}/sources", json=payload).json()["source_id"]
    client.post(f"/api/users/{two}/sources", json=payload)

    assert client.delete(f"/api/users/{one}/sources/{source_id}").status_code == 204
    assert client.get(f"/api/users/{one}/sources").json() == []
    assert len(client.get(f"/api/users/{two}/sources").json()) == 1
    assert _count(factory, "sources") == 1
    assert _count(factory, "user_sources") == 1
    assert client.delete(f"/api/users/{one}/sources/{source_id}").status_code == 404


def test_create_topic(api):
    client, factory = api
    user_id = _add_user(factory, "one@example.com")
    created = client.post(
        f"/api/users/{user_id}/topics",
        json={"name": "  AI  "},
    )
    renamed = client.patch(
        f"/api/users/{user_id}/topics/{created.json()['id']}",
        json={"name": "Игры"},
    )
    listing = client.get(f"/api/users/{user_id}/topics")

    assert created.status_code == 201
    assert created.json()["name"] == "AI"
    assert "description" not in created.json()
    assert created.json()["feed_item_ids"] == []
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Игры"
    assert "description" not in renamed.json()
    assert [topic["name"] for topic in listing.json()] == ["Игры"]
    assert all("description" not in topic for topic in listing.json())


def test_topic_endpoints_ignore_legacy_description_and_reject_empty_patch(api):
    client, factory = api
    user_id = _add_user(factory, "one@example.com")

    created = client.post(
        f"/api/users/{user_id}/topics",
        json={"name": "Backend", "description": "Legacy payload"},
    )
    assert created.status_code == 201
    assert "description" not in created.json()

    topic_id = created.json()["id"]
    empty_patch = client.patch(
        f"/api/users/{user_id}/topics/{topic_id}",
        json={"description": "Only legacy description"},
    )
    assert empty_patch.status_code == 422


def test_folder_description_removed_from_model_schemas_and_migration():
    from pathlib import Path

    from alembic.config import Config
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, inspect

    from app.models.folder import Folder
    from app.schemas.catalog import TopicCreateRequest, TopicResponse, TopicUpdateRequest

    assert "description" not in Folder.__table__.columns
    assert "description" not in TopicCreateRequest.model_fields
    assert "description" not in TopicUpdateRequest.model_fields
    assert "description" not in TopicResponse.model_fields

    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(alembic_cfg)
    assert script.get_heads() == ["0023_drop_folder_description"]

    rev = script.get_revision("0023_drop_folder_description")
    assert rev is not None
    assert rev.down_revision == "0022_source_fk_cascades"

    # Проверяем upgrade() и downgrade() миграции на изолированной SQLite-таблице folders.
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE folders ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                "name TEXT NOT NULL, description TEXT, parent_id INTEGER)"
            )
        )
        conn.execute(
            text("CREATE TABLE other_table (id INTEGER PRIMARY KEY, description TEXT)")
        )
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            rev.module.upgrade()
        folder_cols_after_up = {c["name"] for c in inspect(conn).get_columns("folders")}
        other_cols_after_up = {c["name"] for c in inspect(conn).get_columns("other_table")}
        assert "description" not in folder_cols_after_up
        assert "description" in other_cols_after_up

        with Operations.context(ctx):
            rev.module.downgrade()
        folder_cols_after_down = {
            c["name"]: c for c in inspect(conn).get_columns("folders")
        }
        assert "description" in folder_cols_after_down
        assert folder_cols_after_down["description"]["nullable"] is True
    engine.dispose()


def test_put_feed_item_in_topic(api):
    client, factory = api
    user_id = _add_user(factory, "one@example.com")
    attached = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "youtube", "url": CHANNEL_URL, "name": "Google for Developers"},
    )
    source_id = attached.json()["source_id"]
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO feed_items ("
                "source_id, external_id, body_text, original_url, processing_status"
                ") VALUES (:source_id, 'video-1', 'full text', "
                "'https://www.youtube.com/watch?v=1', 'pending')"
            ),
            {"source_id": source_id},
        )
        session.commit()
        feed_item_id = session.scalar(text("SELECT id FROM feed_items"))

    topic = client.post(f"/api/users/{user_id}/topics", json={"name": "AI"})
    topic_id = topic.json()["id"]
    placed = client.post(
        f"/api/users/{user_id}/topics/{topic_id}/items",
        json={"feed_item_id": feed_item_id},
    )
    listing = client.get(f"/api/users/{user_id}/topics")
    removed = client.delete(f"/api/users/{user_id}/topics/{topic_id}/items/{feed_item_id}")
    after = client.get(f"/api/users/{user_id}/topics")

    assert placed.status_code == 201
    assert placed.json()["feed_item_ids"] == [feed_item_id]
    assert "body_text" not in placed.json()
    assert "title" not in placed.json()
    assert listing.json()[0]["feed_item_ids"] == [feed_item_id]
    assert _count(factory, "feed_items") == 1
    assert removed.status_code == 204
    assert after.json()[0]["feed_item_ids"] == []


@pytest.mark.parametrize(
    ("bad_url", "expected_detail"),
    [
        ("", "Укажите ссылку на источник."),
        (
            "https://t.me/" + "a" * 4097,
            "Некорректный формат ссылки. Укажите публичную ссылку "
            "Telegram, Habr, Reddit или YouTube.",
        ),
    ],
)
def test_source_endpoints_return_russian_422_for_empty_and_overlong_url(
    api, bad_url: str, expected_detail: str
):
    client, factory = api
    user_id = _add_user(factory, "ru422@example.com")
    headers = {"Authorization": f"Bearer {_token(user_id)}"}
    attached = client.post(f"/api/users/{user_id}/sources", json={"type": "reddit", "url": "r/go"})
    assert attached.status_code == 201
    source_id = attached.json()["source_id"]

    for resp in (
        client.raw.post("/api/sources/preview", headers=headers, json={"url": bad_url}),
        client.post(
            f"/api/users/{user_id}/sources",
            json={"type": "telegram", "url": bad_url},
        ),
        client.patch(
            f"/api/users/{user_id}/sources/{source_id}",
            json={"url": bad_url},
        ),
    ):
        assert resp.status_code == 422
        assert resp.json() == {"detail": expected_detail}


@pytest.mark.parametrize(
    ("page_html", "expected_detail"),
    [
        (
            '<html><head><title>Telegram: Contact @person_acc</title></head><body>'
            '<div class="tgme_page_wrap">'
            '<div class="tgme_page_title">Ivan</div>'
            '<div class="tgme_page_extra">@person_acc</div>'
            '<a class="tgme_action_button_new" href="tg://resolve?domain=person_acc">'
            "Send Message</a></div></body></html>",
            "Личные аккаунты Telegram не поддерживаются. "
            "Укажите ссылку на публичный Telegram-канал.",
        ),
        (
            '<html><body><div class="tgme_page_wrap">'
            '<div class="tgme_page_title">Helper Bot</div>'
            '<div class="tgme_page_extra">@helper_bot</div>'
            '<a class="tgme_action_button_new" href="tg://resolve?domain=helper_bot">'
            "Start Bot</a></div></body></html>",
            "Боты Telegram не поддерживаются. Укажите ссылку на публичный Telegram-канал.",
        ),
        (
            '<html><body><div class="tgme_page_wrap">'
            '<div class="tgme_page_title">Dev Chat</div>'
            '<div class="tgme_page_extra">4 321 members, 89 online</div>'
            "</div></body></html>",
            "Группы и супергруппы Telegram не поддерживаются. "
            "Укажите ссылку на публичный Telegram-канал.",
        ),
        (
            '<html><head><title>Telegram: Contact @no_such_ch</title></head><body>'
            '<div class="tgme_page_wrap">'
            '<div class="tgme_page_icon"></div>'
            '<div class="tgme_page_description">Contact @no_such_ch</div>'
            "</div></body></html>",
            "Telegram-канал не найден. Проверьте ссылку на канал.",
        ),
    ],
)
def test_telegram_non_channel_rejected_across_preview_attach_and_patch(
    api, monkeypatch, page_html: str, expected_detail: str
):
    import httpx

    from app.core.safe_http import SafeFetchResult

    monkeypatch.setattr("app.services.source_verification._read_cache", lambda _key: None)
    monkeypatch.setattr(
        "app.services.source_verification._write_cache", lambda _k, _v, **_kw: None
    )
    monkeypatch.setattr(
        "app.services.source_verification._enforce_verify_rate_limit",
        lambda _a: None,
    )

    client, factory = api
    user_id = _add_user(factory, "tg-reject@example.com")
    headers = {"Authorization": f"Bearer {_token(user_id)}"}

    # Создаём валидный источник, чтобы проверить неизменность URL при отклонённом PATCH.
    attached = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "reddit", "url": "r/python"},
    )
    assert attached.status_code == 201
    source_id = attached.json()["source_id"]
    original_url = attached.json()["canonical_url"]

    monkeypatch.setattr(
        "app.services.source_verification.safe_fetch_bounded",
        lambda url, **_kwargs: SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"content-type": "text/html; charset=utf-8"}),
            body=page_html.encode(),
        ),
    )

    for resp in (
        client.raw.post(
            "/api/sources/preview",
            headers=headers,
            json={"url": "https://t.me/not_a_channel"},
        ),
        client.post(
            f"/api/users/{user_id}/sources",
            json={"type": "telegram", "url": "https://t.me/not_a_channel"},
        ),
        client.patch(
            f"/api/users/{user_id}/sources/{source_id}",
            json={"url": "https://t.me/not_a_channel"},
        ),
    ):
        assert resp.status_code == 422
        assert resp.json() == {"detail": expected_detail}

    assert _count(factory, "sources") == 1
    current_sources = client.get(f"/api/users/{user_id}/sources").json()
    assert len(current_sources) == 1
    assert current_sources[0]["canonical_url"] == original_url


def test_telegram_unavailable_fails_closed_503_across_preview_attach_and_patch(api, monkeypatch):
    import httpx

    from app.core.safe_http import SafeFetchResult
    from app.services.source_verification import SANITIZED_503_MESSAGE

    monkeypatch.setattr("app.services.source_verification._read_cache", lambda _key: None)
    monkeypatch.setattr(
        "app.services.source_verification._write_cache", lambda _k, _v, **_kw: None
    )
    monkeypatch.setattr(
        "app.services.source_verification._enforce_verify_rate_limit",
        lambda _a: None,
    )
    monkeypatch.setattr(
        "app.services.source_verification.safe_fetch_bounded",
        lambda url, **_kwargs: SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"content-type": "text/html; charset=utf-8"}),
            body=b"<html><body></body></html>",
        ),
    )

    client, factory = api
    user_id = _add_user(factory, "tg-503@example.com")
    headers = {"Authorization": f"Bearer {_token(user_id)}"}
    attached = client.post(
        f"/api/users/{user_id}/sources",
        json={"type": "reddit", "url": "r/rust"},
    )
    assert attached.status_code == 201
    source_id = attached.json()["source_id"]

    for resp in (
        client.raw.post(
            "/api/sources/preview",
            headers=headers,
            json={"url": "https://t.me/flaky_channel"},
        ),
        client.post(
            f"/api/users/{user_id}/sources",
            json={"type": "telegram", "url": "https://t.me/flaky_channel"},
        ),
        client.patch(
            f"/api/users/{user_id}/sources/{source_id}",
            json={"url": "https://t.me/flaky_channel"},
        ),
    ):
        assert resp.status_code == 503
        assert resp.json() == {"detail": SANITIZED_503_MESSAGE}

    assert _count(factory, "sources") == 1
