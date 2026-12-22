"""Критические тесты fail-closed 401, приватности гостевого preview и анти-спуфинга XFF."""

from __future__ import annotations

from ipaddress import ip_network
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.tokens import issue_token
from app.core.config import get_settings
from app.core.safe_http import SafeFetchResult
from app.db.introspect import clear_introspection_cache
from app.db.session import get_db
from app.main import app


class _InMemoryRedis:
    """Минимальный in-memory Redis для изоляции кэша и rate-limit в тестах preview."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.counters: dict[str, int] = {}

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        return True

    def eval(self, _script: str, numkeys: int, *args: Any) -> list[int]:
        assert numkeys == 1
        key = str(args[0])
        window = int(args[2]) if len(args) >= 3 else int(args[1])
        count = self.counters.get(key, 0) + 1
        self.counters[key] = count
        return [count, window]

    def delete(self, *keys: str) -> int:
        deleted = 0
        for key in keys:
            if key in self.store:
                del self.store[key]
                deleted += 1
            if key in self.counters:
                del self.counters[key]
                deleted += 1
        return deleted


def _tg_channel_html(title: str = "Existing Channel") -> bytes:
    return (
        '<html><body><div class="tgme_page_wrap">'
        f'<div class="tgme_page_title">{title}</div>'
        '<div class="tgme_page_extra">5 000 subscribers</div>'
        '<a class="tgme_action_button_new" href="tg://resolve?domain=ch">View in Telegram</a>'
        "</div></body></html>"
    ).encode()


@pytest.fixture
def preview_env(monkeypatch: pytest.MonkeyPatch):
    """Изолированная SQLite БД с таблицами users, sources, user_sources и счётчиком SQL."""
    from app.core.rate_limit import reset_in_memory_rate_limits
    from app.core.redis import set_redis_client_override
    from app.services import source_verification as sv

    fake_redis = _InMemoryRedis()
    set_redis_client_override(fake_redis)
    reset_in_memory_rate_limits()

    def _fake_fetch(url: str, **_kwargs: Any) -> SafeFetchResult:
        return SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"Content-Type": "text/html; charset=utf-8"}),
            body=_tg_channel_html(),
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    clear_introspection_cache()
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, "
                "password_hash TEXT, is_guest BOOLEAN NOT NULL DEFAULT 0, "
                "last_active_at DATETIME, guest_client_key_hash VARCHAR(64) UNIQUE, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE sources ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, name TEXT NOT NULL, "
                "canonical_url TEXT NOT NULL, external_id TEXT, last_synced_at DATETIME, "
                "sync_status TEXT NOT NULL DEFAULT 'active', last_error TEXT, "
                "last_manual_check_at DATETIME, created_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_sources ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                "source_id INTEGER NOT NULL, enabled BOOLEAN NOT NULL DEFAULT 1, "
                "display_name TEXT, created_at DATETIME, UNIQUE (user_id, source_id))"
            )
        )

    factory = sessionmaker(bind=engine)
    sql_log: list[str] = []

    def _record_sql(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        sql_log.append(statement)

    event.listen(engine, "before_cursor_execute", _record_sql)

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            yield client, factory, sql_log
    finally:
        event.remove(engine, "before_cursor_execute", _record_sql)
        app.dependency_overrides.clear()
        clear_introspection_cache(engine)
        set_redis_client_override(None)
        reset_in_memory_rate_limits()
        engine.dispose()


def _seed_user(factory, email: str = "user@example.com") -> int:
    with factory() as session:
        session.execute(
            text("INSERT INTO users (email, password_hash) VALUES (:email, 'hash')"),
            {"email": email},
        )
        session.commit()
        return int(
            session.scalar(text("SELECT id FROM users WHERE email = :email"), {"email": email})
        )


def _seed_telegram_source(
    factory, canonical_url: str = "https://t.me/existing_channel", name: str = "@existing_channel"
) -> int:
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO sources (type, name, canonical_url, external_id, sync_status) "
                "VALUES ('telegram', :name, :url, NULL, 'active')"
            ),
            {"name": name, "url": canonical_url},
        )
        session.commit()
        return int(
            session.scalar(
                text("SELECT id FROM sources WHERE canonical_url = :url"),
                {"url": canonical_url},
            )
        )


def _make_token(user_id: int, ttl_seconds: int | None = None) -> str:
    settings = get_settings()
    return issue_token(
        user_id=user_id,
        secret=settings.auth_token_secret.get_secret_value(),
        ttl_seconds=settings.auth_token_ttl_seconds if ttl_seconds is None else ttl_seconds,
    )


def _make_expired_token(user_id: int) -> str:
    import jwt

    settings = get_settings()
    return jwt.encode(
        {"sub": str(user_id), "exp": 1, "iat": 0},
        settings.auth_token_secret.get_secret_value(),
        algorithm="HS256",
    )


def _fake_request(client_host: str | None, headers: dict[str, str] | None = None) -> Any:
    return SimpleNamespace(
        client=SimpleNamespace(host=client_host) if client_host is not None else None,
        headers={k.lower(): v for k, v in (headers or {}).items()},
    )


# --- 1. Fail-closed 401 на POST /api/sources/preview ---


@pytest.mark.parametrize(
    "cookie_value",
    [
        "not-a-valid-jwt",
        "",
        "expired",
        "deleted-user",
    ],
)
def test_preview_invalid_cookie_fails_closed_even_with_valid_bearer(
    preview_env, cookie_value: str
) -> None:
    client, factory, _sql_log = preview_env
    cookie_name = get_settings().auth_cookie_name
    user_id = _seed_user(factory)
    valid_bearer = _make_token(user_id)

    if cookie_value == "expired":
        token_in_cookie = _make_expired_token(user_id)
    elif cookie_value == "deleted-user":
        token_in_cookie = _make_token(999_999)
    else:
        token_in_cookie = cookie_value

    response = client.post(
        "/api/sources/preview",
        headers={
            "Authorization": f"Bearer {valid_bearer}",
            "Cookie": f"{cookie_name}={token_in_cookie}",
        },
        json={"url": "https://t.me/some_channel"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert response.headers.get("www-authenticate") == "Bearer"


@pytest.mark.parametrize(
    "auth_header",
    [
        "Bearer invalid-token",
        "Bearer expired",
        "Bearer deleted-user",
        "Basic dXNlcjpwYXNz",
    ],
)
def test_preview_invalid_bearer_without_cookie_fails_closed(preview_env, auth_header: str) -> None:
    client, factory, _sql_log = preview_env
    user_id = _seed_user(factory)

    if auth_header == "Bearer expired":
        auth_header = f"Bearer {_make_expired_token(user_id)}"
    elif auth_header == "Bearer deleted-user":
        auth_header = f"Bearer {_make_token(999_999)}"

    response = client.post(
        "/api/sources/preview",
        headers={"Authorization": auth_header},
        json={"url": "https://t.me/some_channel"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


def test_preview_valid_cookie_and_valid_bearer_return_existing_source_id(preview_env) -> None:
    client, factory, _sql_log = preview_env
    cookie_name = get_settings().auth_cookie_name
    user_id = _seed_user(factory)
    source_id = _seed_telegram_source(factory)
    token = _make_token(user_id)

    by_cookie = client.post(
        "/api/sources/preview",
        headers={"Cookie": f"{cookie_name}={token}"},
        json={"url": "https://t.me/existing_channel"},
    )
    by_bearer = client.post(
        "/api/sources/preview",
        headers={"Authorization": f"Bearer {token}"},
        json={"url": "https://t.me/existing_channel"},
    )

    assert by_cookie.status_code == 200
    assert by_cookie.json()["existing_source_id"] == source_id
    assert by_bearer.status_code == 200
    assert by_bearer.json()["existing_source_id"] == source_id


# --- 2. Приватность гостевого preview (existing_source_id: null, 0 SQL-запросов) ---


def test_preview_pure_guest_returns_null_existing_id_with_zero_db_queries(preview_env) -> None:
    client, factory, sql_log = preview_env
    existing_id = _seed_telegram_source(factory)
    assert existing_id > 0

    sql_log.clear()
    response = client.post(
        "/api/sources/preview",
        json={"url": "https://t.me/existing_channel"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["platform"] == "telegram"
    assert body["canonical_url"] == "https://t.me/existing_channel"
    assert body["existing_source_id"] is None
    assert sql_log == [], f"Гостевой preview не должен выполнять SQL-запросы: {sql_log}"


# --- 3. Анти-спуфинг X-Forwarded-For и right-to-left извлечение IP ---


def test_extract_client_ip_ignores_xff_and_x_real_ip_when_no_trusted_proxies() -> None:
    from app.core.client_ip import extract_client_ip

    req = _fake_request(
        "198.51.100.42",
        headers={
            "X-Forwarded-For": "1.2.3.4, 5.6.7.8",
            "X-Real-IP": "9.9.9.9",
        },
    )
    assert extract_client_ip(req, ()) == "198.51.100.42"


def test_extract_client_ip_ignores_xff_from_untrusted_peer() -> None:
    from app.core.client_ip import extract_client_ip

    trusted = (ip_network("10.0.0.0/8"),)
    req = _fake_request(
        "198.51.100.42",
        headers={
            "X-Forwarded-For": "203.0.113.10",
            "X-Real-IP": "203.0.113.11",
        },
    )
    assert extract_client_ip(req, trusted) == "198.51.100.42"


def test_extract_client_ip_uses_right_to_left_hop_for_trusted_proxy_chain() -> None:
    from app.core.client_ip import extract_client_ip

    trusted = (ip_network("10.0.0.0/8"), ip_network("172.16.0.0/12"))
    req = _fake_request(
        "10.0.0.1",
        headers={
            # Слева клиент подставил 1.2.3.4; справа последний доверенный прокси 172.16.0.2.
            "X-Forwarded-For": "1.2.3.4, 203.0.113.10, 172.16.0.2",
        },
    )
    assert extract_client_ip(req, trusted) == "203.0.113.10"


def test_extract_client_ip_supports_trusted_ipv6_proxy() -> None:
    from app.core.client_ip import extract_client_ip

    trusted = (ip_network("fd00::/8"),)
    req = _fake_request(
        "fd00::1",
        headers={"X-Forwarded-For": "2001:db8::1, 203.0.113.99, fd00::2"},
    )
    assert extract_client_ip(req, trusted) == "203.0.113.99"


def test_extract_client_ip_uses_all_multiple_xff_headers_from_starlette() -> None:
    from starlette.datastructures import Headers

    from app.core.client_ip import extract_client_ip

    trusted = (ip_network("10.0.0.0/8"), ip_network("172.16.0.0/12"))
    # Атакующий передаёт первый XFF, доверенный прокси дописывает второй заголовок.
    req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.1"),
        headers=Headers(
            raw=[
                (b"x-forwarded-for", b"1.2.3.4"),
                (b"x-forwarded-for", b"198.51.100.77, 172.16.0.2"),
            ]
        ),
    )
    assert extract_client_ip(req, trusted) == "198.51.100.77"


def test_settings_rejects_invalid_trusted_proxy_cidrs_immediately() -> None:
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="TRUSTED_PROXY_CIDRS"):
        Settings(trusted_proxy_cidrs="10.0.0.0/8, not-a-cidr")

    valid = Settings(trusted_proxy_cidrs="10.0.0.0/8, fd00::/8")
    assert len(valid.resolved_trusted_proxy_cidrs) == 2


def test_preview_guest_xff_spoofing_cannot_bypass_coarse_30_per_min_limit(
    preview_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.rate_limit import reset_in_memory_rate_limits
    from app.core.redis import set_redis_client_override

    client, _factory, _sql_log = preview_env
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "")
    get_settings.cache_clear()
    reset_in_memory_rate_limits()
    set_redis_client_override(_InMemoryRedis())

    for i in range(30):
        resp = client.post(
            "/api/sources/preview",
            headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
            json={"url": "https://t.me/some_channel"},
        )
        assert resp.status_code == 200, f"Запрос #{i + 1}: {resp.status_code} {resp.text}"

    blocked = client.post(
        "/api/sources/preview",
        headers={"X-Forwarded-For": "203.0.113.250"},
        json={"url": "https://t.me/some_channel"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert blocked.json()["retry_after_seconds"] == int(blocked.headers["Retry-After"])


def test_preview_guest_uncached_telegram_rate_limit_8_per_min_returns_429(
    preview_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.rate_limit import reset_in_memory_rate_limits
    from app.core.redis import set_redis_client_override

    client, _factory, sql_log = preview_env
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "")
    get_settings.cache_clear()
    reset_in_memory_rate_limits()
    set_redis_client_override(_InMemoryRedis())

    sql_log.clear()
    for i in range(8):
        resp = client.post(
            "/api/sources/preview",
            json={"url": f"https://t.me/channel_{i}"},
        )
        assert resp.status_code == 200
        assert resp.json()["existing_source_id"] is None

    limited = client.post(
        "/api/sources/preview",
        json={"url": "https://t.me/channel_8"},
    )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1
    assert limited.json()["retry_after_seconds"] == int(limited.headers["Retry-After"])
    assert sql_log == []
