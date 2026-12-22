"""Контрактные, security- и concurrency-тесты живого гостевого онбординга (008).

Покрывает:
- POST /api/onboarding/guest-complete (happy path, dedup, zero-sources, dispatch failure,
  60s idempotency vs 409 replay, concurrent double-click, registered 409, active guest 200,
  fail-closed 401, invalid/unreachable sources leaving 0 orphan users, read-only GETs);
- POST /api/onboarding/initial-run/retry для гостей (503 pause, 409 ineligible without burning
  IP quota, 429 rate limit without incrementing manual_retry_count, registered unaffected);
- глобальная пауза GUEST_LIVE_RUNS_ENABLED=false, IP fixed-window rate limit и защита от
  спуфинга X-Forwarded-For вне TRUSTED_PROXY_CIDRS;
- POST /api/auth/guest/upgrade (in-place сохранение users.id, всего персонального слоя и
  active/completed UserInitialRun с 0 дубликатов задач, 409 duplicate email / already registered,
  401 missing/expired guest, последующий login, перезапись cookie при login);
- межворкспейсная 403-изоляция (гость A vs гость B vs зарегистрированный C).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.services.onboarding_initial_run as onboarding_service
from app.api.onboarding import get_task_dispatcher
from app.auth.passwords import hash_password
from app.auth.tokens import issue_token
from app.core.config import get_settings
from app.core.rate_limit import reset_in_memory_rate_limits
from app.db.introspect import clear_introspection_cache
from app.db.session import get_db
from app.main import app
from app.models.enums import SourceType
from app.models.user import User
from app.models.user_initial_run import UserInitialRun
from app.models.user_interest import UserInterest
from app.models.user_source import UserSource
from app.services.source_verification import (
    ResolvedSourceIdentity,
    SourceVerificationNotFoundError,
    SourceVerificationUnavailableError,
)

CLIENT_KEY_1 = "guest-client-key-0001-abcdef"
CLIENT_KEY_2 = "guest-client-key-0002-abcdef"
CLIENT_KEY_3 = "guest-client-key-0003-abcdef"
CLIENT_KEY_4 = "guest-client-key-0004-abcdef"


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _create_sqlite_schema(engine) -> None:
    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    clear_introspection_cache(engine)
    ddl = (
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE,
            password_hash TEXT,
            is_guest BOOLEAN NOT NULL DEFAULT 0,
            last_active_at DATETIME,
            guest_client_key_hash VARCHAR(64) UNIQUE,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME,
            CONSTRAINT ck_users_guest_credentials CHECK (
                (is_guest = 1 AND email IS NULL AND password_hash IS NULL
                    AND last_active_at IS NOT NULL)
                OR
                (is_guest = 0 AND email IS NOT NULL AND password_hash IS NOT NULL
                    AND guest_client_key_hash IS NULL)
            )
        )""",
        """CREATE TABLE sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            name TEXT NOT NULL,
            canonical_url TEXT NOT NULL,
            external_id TEXT,
            last_synced_at DATETIME,
            sync_status TEXT NOT NULL DEFAULT 'active',
            last_error TEXT,
            last_manual_check_at DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE user_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source_id INTEGER NOT NULL REFERENCES sources(id),
            enabled BOOLEAN NOT NULL DEFAULT 1,
            display_name TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, source_id)
        )""",
        """CREATE TABLE user_interests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            text TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        )""",
        """CREATE TABLE user_initial_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            status VARCHAR(32) NOT NULL,
            generation INTEGER NOT NULL DEFAULT 1,
            manual_retry_count INTEGER NOT NULL DEFAULT 0,
            lock_retry_count INTEGER NOT NULL DEFAULT 0,
            sources_total INTEGER NOT NULL DEFAULT 0,
            sources_processed INTEGER NOT NULL DEFAULT 0,
            sources_failed INTEGER NOT NULL DEFAULT 0,
            items_collected INTEGER NOT NULL DEFAULT 0,
            items_analyzed INTEGER NOT NULL DEFAULT 0,
            items_reused INTEGER NOT NULL DEFAULT 0,
            reason_code VARCHAR(64),
            task_id VARCHAR(128),
            queued_at DATETIME,
            started_at DATETIME,
            completed_at DATETIME,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE feed_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL REFERENCES sources(id),
            external_id TEXT NOT NULL,
            title TEXT,
            body_text TEXT NOT NULL,
            original_url TEXT NOT NULL,
            author TEXT,
            published_at DATETIME,
            collected_at DATETIME,
            raw_payload TEXT,
            extracted_entities TEXT,
            ai_metadata TEXT,
            content_hash TEXT,
            summary TEXT,
            importance_score REAL,
            processing_status TEXT NOT NULL DEFAULT 'ready',
            comment_refresh_stage INTEGER NOT NULL DEFAULT 0,
            last_comments_synced_at DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        )""",
        """CREATE TABLE content_clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            summary TEXT,
            ai_metadata TEXT,
            importance_score REAL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        )""",
        """CREATE TABLE cluster_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cluster_id INTEGER NOT NULL REFERENCES content_clusters(id),
            feed_item_id INTEGER NOT NULL REFERENCES feed_items(id),
            is_primary BOOLEAN NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL,
            description TEXT,
            parent_id INTEGER REFERENCES folders(id),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        )""",
        """CREATE TABLE feed_item_folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_id INTEGER NOT NULL REFERENCES folders(id),
            feed_item_id INTEGER NOT NULL REFERENCES feed_items(id),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (folder_id, feed_item_id)
        )""",
        """CREATE TABLE favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            target_type TEXT NOT NULL DEFAULT 'feed_item',
            feed_item_id INTEGER REFERENCES feed_items(id),
            cluster_id INTEGER REFERENCES content_clusters(id),
            folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
            note TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            feed_item_id INTEGER REFERENCES feed_items(id),
            cluster_id INTEGER REFERENCES content_clusters(id),
            reaction TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        )""",
        """CREATE TABLE user_item_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            feed_item_id INTEGER REFERENCES feed_items(id),
            cluster_id INTEGER REFERENCES content_clusters(id),
            relevance_score REAL,
            rank_score REAL,
            reason TEXT,
            calculated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            analysis_metadata JSON
        )""",
        """CREATE TABLE digests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            type TEXT NOT NULL DEFAULT 'general',
            title TEXT NOT NULL,
            topic TEXT,
            summary_text TEXT NOT NULL,
            period_start DATETIME NOT NULL,
            period_end DATETIME NOT NULL,
            items_count INTEGER NOT NULL DEFAULT 0,
            items_snapshot JSON NOT NULL,
            is_favorite BOOLEAN NOT NULL DEFAULT 0,
            folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE digest_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            digest_id INTEGER NOT NULL REFERENCES digests(id),
            feed_item_id INTEGER NOT NULL REFERENCES feed_items(id),
            included_updated_at DATETIME
        )""",
        """CREATE TABLE user_digest_settings (
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            period_hours INTEGER NOT NULL DEFAULT 24,
            max_items INTEGER NOT NULL DEFAULT 15,
            default_type TEXT NOT NULL DEFAULT 'general',
            schedule_time TEXT NOT NULL DEFAULT '20:00',
            source_ids JSON,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        )""",
    )
    with engine.begin() as conn:
        for statement in ddl:
            conn.execute(text(statement))


def _stub_verify(parsed, *, actor) -> ResolvedSourceIdentity:
    return ResolvedSourceIdentity(
        platform=parsed.platform,
        canonical_url=parsed.canonical_url,
        external_id=parsed.external_id or parsed.canonical_url,
        name=f"{parsed.platform.value}:{parsed.external_id or 'feed'}",
    )


def _force_in_memory_rate_limit(monkeypatch) -> None:
    """Перенаправляет rate limiter в детерминированный in-memory fallback без живого Redis."""
    from redis.exceptions import RedisError

    def _no_redis():
        raise RedisError("redis disabled in unit test")

    monkeypatch.setattr("app.core.rate_limit.get_redis_client", _no_redis)
    reset_in_memory_rate_limits()


@pytest.fixture
def env(monkeypatch):
    _force_in_memory_rate_limit(monkeypatch)
    monkeypatch.setenv("GUEST_LIVE_RUNS_ENABLED", "true")
    monkeypatch.setenv("GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW", "0")
    monkeypatch.setenv("GUEST_LIVE_RUN_IP_RATE_WINDOW_SECONDS", "3600")
    monkeypatch.setenv("GUEST_RETENTION_DAYS", "7")
    monkeypatch.delenv("TRUSTED_PROXY_CIDRS", raising=False)
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    _create_sqlite_schema(engine)
    factory = sessionmaker(bind=engine)
    dispatched: list[tuple[int, int]] = []
    verified_calls: list[tuple[str, Any]] = []

    def override_db():
        with factory() as db:
            yield db

    def fake_dispatcher(user_id: int, generation: int) -> str:
        dispatched.append((user_id, generation))
        return f"guest-task-{user_id}-gen-{generation}"

    def fake_verify(parsed, *, actor):
        verified_calls.append((parsed.canonical_url, actor))
        return _stub_verify(parsed, actor=actor)

    monkeypatch.setattr(onboarding_service, "verify_and_resolve_source", fake_verify)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_task_dispatcher] = lambda: fake_dispatcher
    try:
        with TestClient(app) as client:
            yield client, factory, dispatched, verified_calls
    finally:
        app.dependency_overrides.clear()
        clear_introspection_cache(engine)
        engine.dispose()
        reset_in_memory_rate_limits()
        get_settings.cache_clear()


def _create_registered_user(
    factory,
    email: str = "registered@example.com",
    password: str = "correct-horse",
) -> int:
    with factory() as session:
        user = User(
            email=email,
            password_hash=hash_password(password),
            is_guest=False,
            last_active_at=None,
            guest_client_key_hash=None,
            created_at=_utc_now(),
        )
        session.add(user)
        session.commit()
        return user.id


def _bearer(user_id: int, *, now: int | None = None, ttl: int = 3600) -> dict[str, str]:
    secret = get_settings().auth_token_secret.get_secret_value()
    token = issue_token(user_id=user_id, secret=secret, ttl_seconds=ttl, now=now)
    return {"Authorization": f"Bearer {token}"}


def _guest_payload(
    client_key: str = CLIENT_KEY_1,
    sources: list[dict[str, Any]] | None = None,
    interests: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    if sources is None:
        sources = [
            {
                "type": "telegram",
                "url": "https://t.me/pg_news",
                "name": "PostgreSQL News",
            }
        ]
    return {
        "client_key": client_key,
        "sources": sources,
        "interests": interests if interests is not None else [{"text": "базы данных"}],
    }


def test_guest_complete_happy_path_sets_cookie_deduplicates_and_enqueues_once(env):
    client, factory, dispatched, verified = env
    resp = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(
            sources=[
                {"type": "telegram", "url": "https://t.me/pg_news", "name": "PG"},
                {"type": "telegram", "url": "https://t.me/pg_news", "name": "PG Duplicate"},
                {"type": "habr", "url": "https://habr.com/ru/flows/develop/articles/"},
            ],
            interests=[{"text": "PostgreSQL"}, {"text": "  postgresql  "}, {"text": "AI"}],
        ),
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["is_guest"] is True
    assert body["token_type"] == "bearer"
    assert body["user_id"] >= 1
    assert body["initial_run"]["status"] == "queued"
    assert body["initial_run"]["is_active"] is True
    assert body["initial_run"]["generation"] == 1
    assert body["initial_run"]["sources_total"] == 2
    assert "task_id" not in body["initial_run"]

    settings = get_settings()
    set_cookie = resp.headers["set-cookie"]
    assert f"{settings.auth_cookie_name}={body['token']}" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert "Path=/" in set_cookie
    assert f"Max-Age={settings.guest_retention_days * 86400}" in set_cookie

    assert dispatched == [(body["user_id"], 1)]
    assert len(verified) == 3

    with factory() as session:
        user = session.get(User, body["user_id"])
        assert user is not None
        assert user.is_guest is True
        assert user.email is None
        assert user.password_hash is None
        assert user.last_active_at is not None
        assert user.guest_client_key_hash is not None
        assert user.guest_client_key_hash != CLIENT_KEY_1
        assert len(session.scalars(select(UserSource)).all()) == 2
        assert sorted(
            item.text for item in session.scalars(select(UserInterest)).all()
        ) == ["AI", "PostgreSQL"]

    # Read-only GETs never trigger extra Celery dispatches.
    assert client.get("/api/onboarding/initial-run").status_code == 200
    assert client.get(f"/api/feed?user_id={body['user_id']}").status_code == 200
    assert dispatched == [(body["user_id"], 1)]


def test_guest_complete_zero_sources_returns_200_skipped_no_tasks(env):
    client, factory, dispatched, verified = env
    resp = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(sources=[], interests=[]),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_guest"] is True
    assert body["initial_run"]["status"] == "skipped"
    assert body["initial_run"]["reason_code"] == "no_active_sources"
    assert body["initial_run"]["sources_total"] == 0
    assert body["initial_run"]["can_retry"] is False
    assert "set-cookie" in resp.headers
    assert dispatched == []
    assert verified == []

    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM users")) == 1
        row = session.scalar(select(UserInitialRun))
        assert row is not None and row.status == "skipped"


def test_guest_complete_dispatch_failure_returns_200_retryable_without_secret_leak(env):
    client, _factory, _dispatched, _verified = env

    def broken(_uid: int, _gen: int) -> str:
        raise RuntimeError("redis://top-secret-pw@broker:6379 down")

    app.dependency_overrides[get_task_dispatcher] = lambda: broken
    resp = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["initial_run"]["status"] == "failed"
    assert body["initial_run"]["reason_code"] == "dispatch_failed"
    assert body["initial_run"]["can_retry"] is True
    assert "set-cookie" in resp.headers
    assert "top-secret-pw" not in resp.text
    assert "broker" not in resp.text


def test_guest_complete_invalid_and_unavailable_sources_leave_zero_orphan_users(env, monkeypatch):
    client, factory, dispatched, _verified = env

    # 422 invalid URL (parse error)
    bad_resp = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(sources=[{"type": "telegram", "url": "https://evil.example/x"}]),
    )
    assert bad_resp.status_code == 422
    assert "set-cookie" not in bad_resp.headers

    # 422 not found from verifier
    def not_found(_parsed, *, actor):
        raise SourceVerificationNotFoundError("Канал не найден")

    monkeypatch.setattr(onboarding_service, "verify_and_resolve_source", not_found)
    nf_resp = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert nf_resp.status_code == 422
    assert "set-cookie" not in nf_resp.headers

    # 503 unavailable from verifier
    def unavailable(_parsed, *, actor):
        raise SourceVerificationUnavailableError("Временно недоступно")

    monkeypatch.setattr(onboarding_service, "verify_and_resolve_source", unavailable)
    unavail_resp = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert unavail_resp.status_code == 503
    assert "set-cookie" not in unavail_resp.headers

    assert dispatched == []
    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM users")) == 0
        assert session.scalar(text("SELECT COUNT(*) FROM user_initial_runs")) == 0


def test_guest_complete_validates_request_schema(env):
    client, factory, dispatched, _verified = env
    assert (
        client.post(
            "/api/onboarding/guest-complete",
            json={**_guest_payload(), "extra_field": "nope"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/onboarding/guest-complete",
            json=_guest_payload(client_key="short"),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/onboarding/guest-complete",
            json=_guest_payload(client_key="ключ-не-ascii-123456789"),
        ).status_code
        == 422
    )
    assert dispatched == []
    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM users")) == 0


def test_guest_complete_replay_within_60s_returns_200_cookie_and_after_60s_returns_409(
    env, monkeypatch
):
    monkeypatch.setenv("GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW", "1")
    get_settings.cache_clear()
    client, factory, dispatched, _verified = env

    first = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert first.status_code == 202
    guest_id = first.json()["user_id"]
    assert dispatched == [(guest_id, 1)]

    # Replay <= 60s without JWT: 200 + cookie, no duplicate task, does NOT burn IP quota!
    client.cookies.clear()
    replay_ok = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert replay_ok.status_code == 200
    assert replay_ok.json()["user_id"] == guest_id
    assert "set-cookie" in replay_ok.headers
    assert dispatched == [(guest_id, 1)]

    # Active guest JWT revisit: 200, no Set-Cookie, does NOT burn IP quota!
    revisit = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert revisit.status_code == 200
    assert revisit.json()["user_id"] == guest_id
    assert "set-cookie" not in revisit.headers
    assert dispatched == [(guest_id, 1)]

    # Age guest beyond 60s replay window -> unauthenticated replay MUST be 409, NO cookie!
    client.cookies.clear()
    with factory() as session:
        session.execute(
            text("UPDATE users SET created_at = :old WHERE id = :id"),
            {"old": _utc_now() - timedelta(seconds=61), "id": guest_id},
        )
        session.commit()

    replay_expired = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert replay_expired.status_code == 409
    assert "set-cookie" not in replay_expired.headers
    assert dispatched == [(guest_id, 1)]


def test_guest_complete_rejects_registered_jwt_with_409_and_bad_creds_with_401(env):
    client, factory, dispatched, verified = env
    reg_id = _create_registered_user(factory)

    # Registered JWT -> 409
    reg_resp = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(),
        headers=_bearer(reg_id),
    )
    assert reg_resp.status_code == 409
    assert "set-cookie" not in reg_resp.headers

    # Fail-closed 401 on invalid/expired cookie or malformed Authorization
    secret = get_settings().auth_token_secret.get_secret_value()
    cookie_name = get_settings().auth_cookie_name
    expired = issue_token(user_id=reg_id, secret=secret, ttl_seconds=1, now=0)
    for bad_cookie in ["corrupt", expired, ""]:
        client.cookies.set(cookie_name, bad_cookie)
        r = client.post(
            "/api/onboarding/guest-complete",
            json=_guest_payload(),
            headers=_bearer(reg_id),
        )
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"
    client.cookies.clear()
    assert (
        client.post(
            "/api/onboarding/guest-complete",
            json=_guest_payload(),
            headers={"Authorization": "Basic abc"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/onboarding/guest-complete",
            json=_guest_payload(),
            headers={"Authorization": "Bearer invalid.jwt.value"},
        ).status_code
        == 401
    )
    assert dispatched == []
    assert verified == []


def test_guest_complete_concurrent_same_client_key_creates_single_user_and_task(
    tmp_path: Path, monkeypatch
):
    db_file = tmp_path / "guest_concurrent.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    _create_sqlite_schema(engine)
    factory = sessionmaker(bind=engine)
    dispatched: list[tuple[int, int]] = []

    monkeypatch.setattr(onboarding_service, "verify_and_resolve_source", _stub_verify)

    def dispatcher(uid: int, gen: int) -> str:
        dispatched.append((uid, gen))
        return f"task-{uid}-{gen}"

    from app.schemas.catalog import SourceAttachRequest
    from app.schemas.interest import InterestCreateRequest

    def worker(_idx: int):
        with factory() as session:
            return onboarding_service.complete_guest_onboarding(
                session,
                client_key=CLIENT_KEY_1,
                sources=[SourceAttachRequest(type=SourceType.TELEGRAM, url="https://t.me/pg_news")],
                interests=[InterestCreateRequest(text="PostgreSQL")],
                dispatcher=dispatcher,
            )

    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(worker, range(6)))

        assert len({r.user_id for r in results}) == 1
        assert sum(1 for r in results if r.enqueued) == 1
        assert sum(1 for r in results if r.replayed) == 5
        assert len(dispatched) == 1
        with factory() as session:
            assert session.scalar(text("SELECT COUNT(*) FROM users")) == 1
            assert session.scalar(text("SELECT COUNT(*) FROM user_initial_runs")) == 1
    finally:
        engine.dispose()


def test_guest_pause_and_ip_rate_limit_with_xff_anti_spoofing(env, monkeypatch):
    client, factory, dispatched, verified = env

    # Global pause -> 503, 0 DB rows, 0 verifications, 0 Celery tasks
    monkeypatch.setenv("GUEST_LIVE_RUNS_ENABLED", "false")
    get_settings.cache_clear()
    paused = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert paused.status_code == 503
    assert paused.json()["code"] == "guest_live_runs_paused"
    assert dispatched == []
    assert verified == []
    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM users")) == 0

    # IP rate limit = 1 per window, spoofed X-Forwarded-For ignored when TRUSTED_PROXY_CIDRS empty
    monkeypatch.setenv("GUEST_LIVE_RUNS_ENABLED", "true")
    monkeypatch.setenv("GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW", "1")
    monkeypatch.setenv("GUEST_LIVE_RUN_IP_RATE_WINDOW_SECONDS", "120")
    get_settings.cache_clear()
    reset_in_memory_rate_limits()

    first = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(client_key=CLIENT_KEY_1),
        headers={"X-Forwarded-For": "198.51.100.1"},
    )
    assert first.status_code == 202
    assert len(dispatched) == 1
    verified_count_after_first = len(verified)

    client.cookies.clear()
    spoofed = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(client_key=CLIENT_KEY_2),
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert spoofed.status_code == 429
    assert int(spoofed.headers["retry-after"]) >= 1
    body = spoofed.json()
    assert body["code"] == "guest_live_run_rate_limited"
    assert body["retry_after_seconds"] >= 1
    assert len(dispatched) == 1
    assert len(verified) == verified_count_after_first
    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM users")) == 1

    # Trusted proxy CIDR allows distinct rightmost untrusted XFF hop
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "127.0.0.1/32,10.0.0.0/8")
    get_settings.cache_clear()
    from app.core.client_ip import extract_client_ip

    class _FakeReq:
        client = type("C", (), {"host": "10.0.0.5"})()
        headers = {"x-forwarded-for": "198.51.100.7, 203.0.113.42, 10.0.0.2"}

    assert extract_client_ip(_FakeReq(), get_settings().resolved_trusted_proxy_cidrs) == (
        "203.0.113.42"
    )
    assert extract_client_ip(_FakeReq(), ()) == "10.0.0.5"


def test_guest_retry_policy_pause_409_no_quota_burn_and_429_no_mutation(env, monkeypatch):
    client, factory, dispatched, _verified = env
    reg_id = _create_registered_user(factory)

    # Create guest via guest-complete
    resp = client.post("/api/onboarding/guest-complete", json=_guest_payload())
    assert resp.status_code == 202
    guest_id = resp.json()["user_id"]
    guest_headers = _bearer(guest_id)
    client.cookies.clear()

    # Ineligible 409 retry (status=queued) does NOT burn IP quota!
    monkeypatch.setenv("GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW", "1")
    get_settings.cache_clear()
    reset_in_memory_rate_limits()

    ineligible = client.post("/api/onboarding/initial-run/retry", headers=guest_headers)
    assert ineligible.status_code == 409

    # Mark guest run failed -> quota is still untouched (1 remaining)!
    with factory() as session:
        session.execute(
            text(
                "UPDATE user_initial_runs "
                "SET status = 'failed', reason_code = 'all_sources_failed', completed_at = :now "
                "WHERE user_id = :uid"
            ),
            {"now": _utc_now(), "uid": guest_id},
        )
        session.commit()

    # Pause -> 503 without incrementing manual_retry_count or generation
    monkeypatch.setenv("GUEST_LIVE_RUNS_ENABLED", "false")
    get_settings.cache_clear()
    paused = client.post("/api/onboarding/initial-run/retry", headers=guest_headers)
    assert paused.status_code == 503
    assert paused.json()["code"] == "guest_live_runs_paused"
    with factory() as session:
        row = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == guest_id))
        assert row is not None
        assert row.manual_retry_count == 0
        assert row.generation == 1

    # Registered user retry is NOT blocked by GUEST_LIVE_RUNS_ENABLED=false
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO user_sources (user_id, source_id, enabled) "
                "SELECT :uid, id, 1 FROM sources LIMIT 1"
            ),
            {"uid": reg_id},
        )
        session.add(
            UserInitialRun(
                user_id=reg_id,
                status="failed",
                generation=1,
                manual_retry_count=0,
                lock_retry_count=0,
                sources_total=1,
                sources_processed=0,
                sources_failed=1,
                items_collected=0,
                items_analyzed=0,
                items_reused=0,
                reason_code="all_sources_failed",
                queued_at=_utc_now(),
                completed_at=_utc_now(),
                created_at=_utc_now(),
                updated_at=_utc_now(),
            )
        )
        session.commit()
    reg_retry = client.post("/api/onboarding/initial-run/retry", headers=_bearer(reg_id))
    assert reg_retry.status_code == 202

    # Unpause: 1st eligible guest retry succeeds (burns the 1 token)
    monkeypatch.setenv("GUEST_LIVE_RUNS_ENABLED", "true")
    get_settings.cache_clear()
    ok_retry = client.post("/api/onboarding/initial-run/retry", headers=guest_headers)
    assert ok_retry.status_code == 202
    assert ok_retry.json()["generation"] == 2
    assert ok_retry.json()["manual_retries_used"] == 1

    # Mark failed again -> 2nd retry hits 429 WITHOUT incrementing manual_retry_count/generation!
    with factory() as session:
        session.execute(
            text(
                "UPDATE user_initial_runs "
                "SET status = 'failed', reason_code = 'all_sources_failed', completed_at = :now "
                "WHERE user_id = :uid"
            ),
            {"now": _utc_now(), "uid": guest_id},
        )
        session.commit()
    dispatches_before = len(dispatched)
    limited = client.post("/api/onboarding/initial-run/retry", headers=guest_headers)
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1
    assert limited.json()["code"] == "guest_live_run_rate_limited"
    assert len(dispatched) == dispatches_before
    with factory() as session:
        row = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == guest_id))
        assert row is not None
        assert row.manual_retry_count == 1
        assert row.generation == 2


def test_cross_workspace_isolation_and_expired_guest_ttl(env):
    client, factory, _dispatched, _verified = env
    reg_id = _create_registered_user(factory)

    r_a = client.post(
        "/api/onboarding/guest-complete", json=_guest_payload(client_key=CLIENT_KEY_1)
    )
    client.cookies.clear()
    r_b = client.post(
        "/api/onboarding/guest-complete", json=_guest_payload(client_key=CLIENT_KEY_2)
    )
    client.cookies.clear()
    guest_a = r_a.json()["user_id"]
    guest_b = r_b.json()["user_id"]
    headers_a = _bearer(guest_a)

    # Guest A cannot access Guest B or Registered C resources -> 403
    for target_id in (guest_b, reg_id):
        assert client.get(f"/api/users/{target_id}/sources", headers=headers_a).status_code == 403
        assert (
            client.post(
                f"/api/users/{target_id}/sources",
                json={"type": "telegram", "url": "https://t.me/other"},
                headers=headers_a,
            ).status_code
            == 403
        )
        assert (
            client.get(f"/api/users/{target_id}/interests", headers=headers_a).status_code == 403
        )
        assert (
            client.get(f"/api/feed?user_id={target_id}", headers=headers_a).status_code == 403
        )
        assert (
            client.get(f"/api/digests?user_id={target_id}", headers=headers_a).status_code == 403
        )

    # Expire Guest A via last_active_at (JWT exp is STILL valid!)
    with factory() as session:
        session.execute(
            text("UPDATE users SET last_active_at = :old WHERE id = :id"),
            {"old": _utc_now() - timedelta(days=8), "id": guest_a},
        )
        session.commit()

    # Fail-closed 401 across all protected & optional-auth endpoints
    assert client.get("/api/auth/me", headers=headers_a).status_code == 401
    assert client.get(f"/api/feed?user_id={guest_a}", headers=headers_a).status_code == 401
    assert (
        client.post(
            "/api/onboarding/guest-complete",
            json=_guest_payload(client_key=CLIENT_KEY_3),
            headers=headers_a,
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/guest/upgrade",
            json={"email": "late@example.com", "password": "strong-password"},
            headers=headers_a,
        ).status_code
        == 401
    )
    assert (
        client.post("/api/onboarding/initial-run/retry", headers=headers_a).status_code == 401
    )


def test_guest_upgrade_in_place_preserves_personal_layer_and_initial_run(env):
    client, factory, dispatched, _verified = env
    existing_reg_id = _create_registered_user(factory, email="taken@example.com")

    # Create active Live Guest with sources + interests + queued initial run
    created = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(client_key=CLIENT_KEY_1),
    )
    assert created.status_code == 202
    guest_id = created.json()["user_id"]
    dispatches_before = len(dispatched)

    # Seed full personal layer for the Live Guest
    with factory() as session:
        source_id = session.scalar(text("SELECT id FROM sources LIMIT 1"))
        session.execute(
            text(
                "INSERT INTO feed_items "
                "(source_id, external_id, title, body_text, original_url, processing_status) "
                "VALUES (:sid, 'ext-1', 'T1', 'Body', 'https://t.me/pg_news/1', 'ready')"
            ),
            {"sid": source_id},
        )
        item_id = session.scalar(text("SELECT id FROM feed_items LIMIT 1"))
        session.execute(
            text("INSERT INTO folders (user_id, name) VALUES (:uid, 'Read later')"),
            {"uid": guest_id},
        )
        folder_id = session.scalar(text("SELECT id FROM folders LIMIT 1"))
        session.execute(
            text(
                "INSERT INTO favorites (user_id, target_type, feed_item_id, folder_id) "
                "VALUES (:uid, 'feed_item', :iid, :fid)"
            ),
            {"uid": guest_id, "iid": item_id, "fid": folder_id},
        )
        session.execute(
            text(
                "INSERT INTO feedback (user_id, feed_item_id, reaction) "
                "VALUES (:uid, :iid, 'like')"
            ),
            {"uid": guest_id, "iid": item_id},
        )
        session.execute(
            text(
                "INSERT INTO user_item_scores (user_id, feed_item_id, relevance_score, rank_score) "
                "VALUES (:uid, :iid, 0.9, 0.95)"
            ),
            {"uid": guest_id, "iid": item_id},
        )
        session.execute(
            text(
                "INSERT INTO digests "
                "(user_id, type, title, summary_text, period_start, period_end, "
                "items_count, items_snapshot, folder_id) "
                "VALUES (:uid, 'general', 'D1', 'Summary', :now, :now, 1, '[]', :fid)"
            ),
            {"uid": guest_id, "now": _utc_now(), "fid": folder_id},
        )
        digest_id = session.scalar(text("SELECT id FROM digests LIMIT 1"))
        session.execute(
            text("INSERT INTO digest_items (digest_id, feed_item_id) VALUES (:did, :iid)"),
            {"did": digest_id, "iid": item_id},
        )
        session.execute(
            text("INSERT INTO user_digest_settings (user_id) VALUES (:uid)"),
            {"uid": guest_id},
        )
        session.commit()

    # Duplicate email -> 409, guest workspace intact & still guest
    dup = client.post(
        "/api/auth/guest/upgrade",
        json={"email": "Taken@Example.com", "password": "new-password-1"},
    )
    assert dup.status_code == 409
    assert dup.json() == {"detail": "Email already registered"}
    assert client.get("/api/auth/me").json() == {
        "user_id": guest_id,
        "email": None,
        "is_guest": True,
        "guest_unrestricted_mode": False,
    }

    # Successful in-place upgrade
    upgraded = client.post(
        "/api/auth/guest/upgrade",
        json={"email": "NewOwner@Example.com", "password": "new-password-1"},
    )
    assert upgraded.status_code == 200, upgraded.text
    body = upgraded.json()
    assert body["user_id"] == guest_id
    assert body["email"] == "newowner@example.com"
    assert body["is_guest"] is False
    assert "set-cookie" in upgraded.headers
    assert len(dispatched) == dispatches_before

    with factory() as session:
        user = session.get(User, guest_id)
        assert user is not None
        assert user.is_guest is False
        assert user.email == "newowner@example.com"
        assert user.password_hash is not None and user.password_hash.startswith("scrypt$")
        assert user.guest_client_key_hash is None
        assert user.updated_at is not None

        for table in (
            "user_sources",
            "user_interests",
            "folders",
            "favorites",
            "feedback",
            "user_item_scores",
            "digests",
            "user_digest_settings",
            "user_initial_runs",
        ):
            assert session.scalar(
                text(f"SELECT COUNT(*) FROM {table} WHERE user_id = :uid"),
                {"uid": guest_id},
            ) >= 1

    # Upgrade again by already-registered user -> 409
    again = client.post(
        "/api/auth/guest/upgrade",
        json={"email": "another@example.com", "password": "new-password-2"},
    )
    assert again.status_code == 409

    # Subsequent login with new credentials works and returns same user_id
    client.cookies.clear()
    login_new = client.post(
        "/api/auth/login",
        json={"email": "newowner@example.com", "password": "new-password-1"},
    )
    assert login_new.status_code == 200
    assert login_new.json()["user_id"] == guest_id
    assert login_new.json()["is_guest"] is False
    assert client.get("/api/auth/me").json()["is_guest"] is False

    # Logging into another existing account from a Live Guest cookie overwrites cookie cleanly
    client.cookies.clear()
    g2 = client.post(
        "/api/onboarding/guest-complete", json=_guest_payload(client_key=CLIENT_KEY_4)
    )
    assert g2.status_code == 202
    g2_id = g2.json()["user_id"]
    with factory() as session:
        session.execute(
            text("UPDATE users SET password_hash = :pw WHERE id = :id"),
            {"pw": hash_password("existing-pass"), "id": existing_reg_id},
        )
        session.commit()
    swap = client.post(
        "/api/auth/login",
        json={"email": "taken@example.com", "password": "existing-pass"},
    )
    assert swap.status_code == 200
    assert swap.json()["user_id"] == existing_reg_id
    assert client.get("/api/auth/me").json() == {
        "user_id": existing_reg_id,
        "email": "taken@example.com",
        "is_guest": False,
        "guest_unrestricted_mode": False,
    }
    assert existing_reg_id != g2_id


@pytest.mark.parametrize(
    ("page_html", "expected_status", "expected_detail"),
    [
        (
            '<html><body><div class="tgme_page_wrap">'
            '<div class="tgme_page_title">Alex</div>'
            '<div class="tgme_page_extra">@alex_personal</div>'
            '<a class="tgme_action_button_new" href="tg://resolve?domain=alex_personal">'
            "Send Message</a></div></body></html>",
            422,
            "Личные аккаунты Telegram не поддерживаются. "
            "Укажите ссылку на публичный Telegram-канал.",
        ),
        (
            '<html><body><div class="tgme_page_wrap">'
            '<div class="tgme_page_title">Group Chat</div>'
            '<div class="tgme_page_extra">500 members, 12 online</div>'
            "</div></body></html>",
            422,
            "Группы и супергруппы Telegram не поддерживаются. "
            "Укажите ссылку на публичный Telegram-канал.",
        ),
        (
            "<html><body></body></html>",
            503,
            "Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту.",
        ),
    ],
)
def test_guest_complete_direct_telegram_verification_rejects_non_channel_and_503_with_zero_writes(
    env, monkeypatch, page_html: str, expected_status: int, expected_detail: str
):
    import httpx

    from app.core.safe_http import SafeFetchResult
    from app.services import source_verification as sv

    client, factory, dispatched, _verified = env
    monkeypatch.setattr(
        onboarding_service, "verify_and_resolve_source", sv.verify_and_resolve_source
    )
    monkeypatch.setattr(sv, "_read_cache", lambda _key: None)
    monkeypatch.setattr(sv, "_write_cache", lambda _k, _v, **_kw: None)
    monkeypatch.setattr(sv, "_enforce_verify_rate_limit", lambda _a: None)
    monkeypatch.setattr(
        sv,
        "safe_fetch_bounded",
        lambda url, **_kwargs: SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"content-type": "text/html; charset=utf-8"}),
            body=page_html.encode(),
        ),
    )

    resp = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(
            sources=[{"type": "telegram", "url": "https://t.me/alex_personal"}],
        ),
    )

    assert resp.status_code == expected_status
    assert resp.json() == {"detail": expected_detail}
    assert "set-cookie" not in resp.headers
    assert dispatched == []
    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM users")) == 0
        assert session.scalar(text("SELECT COUNT(*) FROM sources")) == 0
        assert session.scalar(text("SELECT COUNT(*) FROM user_sources")) == 0
        assert session.scalar(text("SELECT COUNT(*) FROM user_initial_runs")) == 0


def test_guest_complete_exposes_guest_unrestricted_mode(env, monkeypatch):
    client, _factory, _dispatched, _verified = env

    resp_default = client.post(
        "/api/onboarding/guest-complete",
        json=_guest_payload(client_key=CLIENT_KEY_1),
    )
    assert resp_default.status_code == 202
    assert resp_default.json()["guest_unrestricted_mode"] is False

    client.cookies.clear()
    monkeypatch.setenv("GUEST_UNRESTRICTED_MODE", "true")
    get_settings.cache_clear()
    try:
        resp_unrestricted = client.post(
            "/api/onboarding/guest-complete",
            json=_guest_payload(client_key=CLIENT_KEY_2),
        )
        assert resp_unrestricted.status_code == 202
        assert resp_unrestricted.json()["guest_unrestricted_mode"] is True

        me_resp = client.get("/api/auth/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["guest_unrestricted_mode"] is True
    finally:
        monkeypatch.delenv("GUEST_UNRESTRICTED_MODE", raising=False)
        get_settings.cache_clear()
