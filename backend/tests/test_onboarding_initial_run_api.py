"""API-, негативные и concurrency-тесты однократного первичного запуска онбординга."""

from __future__ import annotations

import importlib.util
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.onboarding import get_task_dispatcher
from app.auth.tokens import issue_token
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.introspect import clear_introspection_cache
from app.db.session import get_db
from app.main import app
from app.models import UserInitialRun
from app.schemas.onboarding import ALLOWED_REASON_CODES, resolve_initial_run_message
from app.services.onboarding_initial_run import (
    claim_running_generation,
    complete_onboarding,
    finalize_initial_run,
    get_initial_run_status,
    record_lock_retry,
    touch_heartbeat,
)
from tests.auth_helpers import auth_headers

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0019_user_initial_runs.py"
)

ONBOARDING_ROUTES = [
    ("POST", "/api/onboarding/complete"),
    ("GET", "/api/onboarding/initial-run"),
    ("POST", "/api/onboarding/initial-run/retry"),
]


def _create_sqlite_schema(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT UNIQUE,
                    password_hash TEXT,
                    is_guest BOOLEAN NOT NULL DEFAULT 0,
                    last_active_at DATETIME,
                    guest_client_key_hash VARCHAR(64) UNIQUE,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME,
                    CONSTRAINT ck_users_guest_credentials CHECK (
                        (is_guest = 1 AND email IS NULL AND password_hash IS NULL
                            AND last_active_at IS NOT NULL)
                        OR
                        (is_guest = 0 AND email IS NOT NULL AND password_hash IS NOT NULL
                            AND guest_client_key_hash IS NULL)
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    type TEXT NOT NULL,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT,
                    enabled BOOLEAN NOT NULL DEFAULT 1,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE user_sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    source_id INTEGER NOT NULL REFERENCES sources(id),
                    enabled BOOLEAN NOT NULL DEFAULT 1,
                    display_name TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (user_id, source_id)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE user_initial_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                    status VARCHAR(32) NOT NULL CHECK (
                        status IN (
                            'queued',
                            'running',
                            'completed',
                            'completed_with_warnings',
                            'skipped',
                            'failed'
                        )
                    ),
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
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    CHECK (
                        generation >= 1
                        AND manual_retry_count >= 0
                        AND lock_retry_count >= 0
                        AND sources_total >= 0
                        AND sources_processed >= 0
                        AND sources_failed >= 0
                        AND items_collected >= 0
                        AND items_analyzed >= 0
                        AND items_reused >= 0
                    )
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX ix_user_initial_runs_status_updated_at
                ON user_initial_runs (status, updated_at)
                """
            )
        )


def _seed_users_and_sources(factory) -> None:
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(1, 'alice@example.test', 'unused'), "
                "(2, 'bob@example.test', 'unused'), "
                "(3, 'empty@example.test', 'unused')"
            )
        )
        session.execute(
            text(
                "INSERT INTO sources (id, type, url, title, enabled) VALUES "
                "(10, 'telegram', 'https://t.me/pg_news', 'PG News', 1), "
                "(11, 'habr', 'https://habr.com/ru/all/', 'Habr', 1)"
            )
        )
        session.execute(
            text(
                "INSERT INTO user_sources (user_id, source_id, enabled) VALUES "
                "(1, 10, 1), (1, 11, 1), "
                "(2, 10, 1), "
                "(3, 10, 0)"
            )
        )
        session.commit()


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.fixture
def env():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    _create_sqlite_schema(engine)
    factory = sessionmaker(bind=engine)
    _seed_users_and_sources(factory)
    dispatched: list[tuple[int, int]] = []

    def override_db():
        with factory() as db:
            yield db

    def fake_dispatcher(user_id: int, generation: int) -> str:
        dispatched.append((user_id, generation))
        return f"celery-task-{user_id}-gen-{generation}"

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_task_dispatcher] = lambda: fake_dispatcher
    try:
        with TestClient(app) as client:
            yield client, factory, dispatched
    finally:
        app.dependency_overrides.clear()
        clear_introspection_cache(engine)
        engine.dispose()


def test_config_onboarding_defaults():
    settings = Settings()
    assert settings.scheduled_pipeline_enabled is False
    assert settings.onboarding_initial_run_source_limit == 5
    assert settings.onboarding_initial_run_ai_limit == 15
    assert settings.onboarding_initial_run_max_manual_retries == 2
    assert settings.onboarding_initial_run_lock_max_retries == 5
    assert settings.onboarding_initial_run_lock_backoff_base_seconds == 15
    assert settings.onboarding_initial_run_lock_backoff_max_seconds == 120
    assert settings.onboarding_initial_run_queued_timeout_seconds == 180
    assert settings.onboarding_initial_run_running_timeout_seconds == 600
    assert settings.onboarding_initial_run_enrichment_concurrency == 4


def test_complete_onboarding_happy_path_and_non_blocking_enqueue(env):
    client, factory, dispatched = env
    response = client.post("/api/onboarding/complete", headers=auth_headers(1))
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["is_active"] is True
    assert body["generation"] == 1
    assert body["sources_total"] == 2
    assert body["sources_processed"] == 0
    assert body["sources_failed"] == 0
    assert body["items_collected"] == 0
    assert body["items_analyzed"] == 0
    assert body["items_reused"] == 0
    assert body["reason_code"] is None
    assert body["message"] == (
        "Ставим первичную синхронизацию в очередь — скоро в ленте появятся материалы."
    )
    assert body["can_retry"] is False
    assert body["manual_retries_used"] == 0
    assert body["manual_retries_remaining"] == 2
    assert body["queued_at"].endswith("Z")
    assert body["updated_at"].endswith("Z")
    assert body["started_at"] is None
    assert body["completed_at"] is None
    assert "task_id" not in body
    assert dispatched == [(1, 1)]

    with factory() as session:
        row = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == 1))
        assert row is not None
        assert row.task_id == "celery-task-1-gen-1"


def test_complete_onboarding_accepts_empty_json_body_for_guest_migration(env):
    client, _factory, dispatched = env
    response = client.post("/api/onboarding/complete", json={}, headers=auth_headers(2))
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "queued"
    assert response.json()["sources_total"] == 1
    assert dispatched == [(2, 1)]


def test_delete_account_cleans_user_initial_runs_only(env):
    client, factory, _dispatched = env
    assert client.post("/api/onboarding/complete", headers=auth_headers(1)).status_code == 202
    assert client.post("/api/onboarding/complete", headers=auth_headers(2)).status_code == 202

    deleted = client.delete("/api/auth/me", headers=auth_headers(1))
    assert deleted.status_code == 204

    with factory() as session:
        assert session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == 1)) is None
        assert session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == 2)) is not None
        assert session.scalar(text("SELECT COUNT(*) FROM sources")) == 2


@pytest.mark.parametrize("method,url", ONBOARDING_ROUTES)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-User-Id": "1"},
        {"Authorization": "Bearer 1"},
    ],
)
def test_onboarding_routes_reject_unauthenticated(env, method, url, headers):
    client, _factory, dispatched = env
    resp = client.request(method, url, headers=headers)
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert resp.json() == {"detail": "Not authenticated"}
    assert dispatched == []


@pytest.mark.parametrize("method,url", ONBOARDING_ROUTES)
def test_onboarding_routes_fail_closed_on_bad_cookie_with_valid_bearer(env, method, url):
    client, _factory, dispatched = env
    secret = get_settings().auth_token_secret.get_secret_value()
    cookie_name = get_settings().auth_cookie_name
    expired = issue_token(user_id=1, secret=secret, ttl_seconds=1, now=0)
    for bad_cookie in ["invalid-token", expired, ""]:
        client.cookies.set(cookie_name, bad_cookie)
        resp = client.request(method, url, headers=auth_headers(1))
        assert resp.status_code == 401
        assert resp.headers["www-authenticate"] == "Bearer"
    assert dispatched == []


def test_cross_user_isolation_and_cookie_precedence(env):
    client, _factory, dispatched = env
    secret = get_settings().auth_token_secret.get_secret_value()
    cookie_name = get_settings().auth_cookie_name
    alice_cookie = issue_token(user_id=1, secret=secret, ttl_seconds=3600)

    # Даже если в query передан чужой user_id=2, используется JWT пользователя 1.
    resp_complete = client.post("/api/onboarding/complete?user_id=2", headers=auth_headers(1))
    assert resp_complete.status_code == 202
    assert dispatched == [(1, 1)]

    bob_status = client.get("/api/onboarding/initial-run?user_id=1", headers=auth_headers(2))
    assert bob_status.status_code == 200
    assert bob_status.json()["status"] == "not_started"
    assert bob_status.json()["generation"] == 0

    # При валидной cookie Alice и Bearer Bob побеждает cookie Alice.
    client.cookies.set(cookie_name, alice_cookie)
    resp = client.get("/api/onboarding/initial-run", headers=auth_headers(2))
    assert resp.status_code == 200
    assert resp.json()["status"] == "queued"
    assert resp.json()["generation"] == 1


def test_get_initial_run_preexisting_user_is_read_only(env):
    client, factory, dispatched = env
    resp = client.get("/api/onboarding/initial-run", headers=auth_headers(1))
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "not_started"
    assert body["is_active"] is False
    assert body["generation"] == 0
    assert body["reason_code"] is None
    assert body["message"] is None
    assert body["can_retry"] is False
    assert body["manual_retries_used"] == 0
    assert body["manual_retries_remaining"] == 2
    assert "task_id" not in body
    assert dispatched == []

    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM user_initial_runs")) == 0


def test_complete_onboarding_idempotent_repeat_and_terminal_revisit(env):
    client, factory, dispatched = env
    first = client.post("/api/onboarding/complete", headers=auth_headers(1))
    second = client.post("/api/onboarding/complete", headers=auth_headers(1))
    assert first.status_code == 202
    assert second.status_code == 200
    assert second.json()["status"] == "queued"
    assert dispatched == [(1, 1)]

    for terminal_status, reason_code in [
        ("completed", None),
        ("completed_with_warnings", "partial_source_failure"),
        ("skipped", "no_active_sources"),
    ]:
        with factory() as session:
            session.execute(
                text(
                    "UPDATE user_initial_runs "
                    "SET status = :status, reason_code = :reason, completed_at = :now "
                    "WHERE user_id = 1"
                ),
                {"status": terminal_status, "reason": reason_code, "now": _utc_now()},
            )
            session.commit()
        revisit = client.post("/api/onboarding/complete", headers=auth_headers(1))
        assert revisit.status_code == 200
        assert revisit.json()["status"] == terminal_status
        assert dispatched == [(1, 1)]


def test_complete_onboarding_concurrent_enqueues_once(tmp_path: Path):
    db_file = tmp_path / "concurrent.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    _create_sqlite_schema(engine)
    factory = sessionmaker(bind=engine)
    _seed_users_and_sources(factory)

    dispatched: list[tuple[int, int]] = []

    def dispatcher(user_id: int, generation: int) -> str:
        dispatched.append((user_id, generation))
        return f"task-{user_id}-{generation}"

    def worker(_idx: int):
        with factory() as session:
            return complete_onboarding(session, 1, dispatcher=dispatcher)

    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(worker, range(6)))
        assert sum(1 for item in results if item.enqueued) == 1
        assert sum(1 for item in results if not item.enqueued) == 5
        assert dispatched == [(1, 1)]
        with factory() as session:
            assert session.scalar(text("SELECT COUNT(*) FROM user_initial_runs")) == 1
    finally:
        engine.dispose()


def test_complete_onboarding_recovers_from_integrity_error_without_enqueue(env):
    _client, factory, dispatched = env
    with factory() as setup_session:
        setup_session.add(
            UserInitialRun(
                user_id=1,
                status="completed",
                generation=1,
                manual_retry_count=0,
                lock_retry_count=0,
                sources_total=2,
                sources_processed=2,
                sources_failed=0,
                items_collected=5,
                items_analyzed=3,
                items_reused=2,
                reason_code=None,
                queued_at=_utc_now(),
                started_at=_utc_now(),
                completed_at=_utc_now(),
                created_at=_utc_now(),
                updated_at=_utc_now(),
            )
        )
        setup_session.commit()

    def raise_integrity(_session: Session, _user_id: int, *, for_update: bool):
        return None

    with factory() as race_session:
        # Имитируем гонку: SELECT не видит строку, а INSERT получает IntegrityError.
        original_commit = race_session.commit
        first_call = {"flag": True}

        def flaky_commit():
            if first_call["flag"]:
                first_call["flag"] = False
                raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))
            return original_commit()

        race_session.commit = flaky_commit  # type: ignore[method-assign]
        import app.services.onboarding_initial_run as service_module

        old_load = service_module._load_run
        calls = {"n": 0}

        def staged_load(session: Session, user_id: int, *, for_update: bool):
            calls["n"] += 1
            if calls["n"] == 1:
                return raise_integrity(session, user_id, for_update=for_update)
            return old_load(session, user_id, for_update=for_update)

        service_module._load_run = staged_load
        try:
            result = complete_onboarding(
                race_session,
                1,
                dispatcher=lambda uid, gen: dispatched.append((uid, gen)) or "never",
            )
        finally:
            service_module._load_run = old_load

    assert result.enqueued is False
    assert result.response.status == "completed"
    assert dispatched == []


def test_complete_onboarding_zero_active_sources_is_skipped(env):
    client, _factory, dispatched = env
    # Пользователь 3 имеет только выключенный источник (enabled=0).
    resp = client.post("/api/onboarding/complete", headers=auth_headers(3))
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "skipped"
    assert body["reason_code"] == "no_active_sources"
    assert body["is_active"] is False
    assert body["message"] is None
    assert body["can_retry"] is False
    assert dispatched == []


def test_complete_onboarding_dispatch_failure_records_failed_without_leaking_error(env):
    client, _factory, _dispatched = env

    def broken_dispatcher(_user_id: int, _generation: int) -> str:
        raise RuntimeError("redis://secret-password@internal-broker:6379 refused")

    app.dependency_overrides[get_task_dispatcher] = lambda: broken_dispatcher
    resp = client.post("/api/onboarding/complete", headers=auth_headers(1))
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "failed"
    assert body["reason_code"] == "dispatch_failed"
    assert body["is_active"] is False
    assert body["can_retry"] is True
    assert body["manual_retries_used"] == 0
    assert body["manual_retries_remaining"] == 2
    assert body["message"] == "Не удалось поставить синхронизацию в очередь. Попробуйте ещё раз."
    assert "secret-password" not in resp.text
    assert "internal-broker" not in resp.text
    assert "RuntimeError" not in resp.text


@pytest.mark.parametrize(
    ("initial_status", "age_seconds", "expected_status", "expected_reason"),
    [
        ("queued", 179, "queued", None),
        ("queued", 181, "failed", "stalled_timeout"),
        ("running", 599, "running", None),
        ("running", 601, "failed", "stalled_timeout"),
    ],
)
def test_lazy_staleness_timeout_on_get(
    env,
    initial_status: str,
    age_seconds: int,
    expected_status: str,
    expected_reason: str | None,
):
    client, factory, _dispatched = env
    now = _utc_now()
    stale_at = now - timedelta(seconds=age_seconds)
    with factory() as session:
        session.add(
            UserInitialRun(
                user_id=1,
                status=initial_status,
                generation=1,
                manual_retry_count=0,
                lock_retry_count=0,
                sources_total=2,
                sources_processed=0,
                sources_failed=0,
                items_collected=0,
                items_analyzed=0,
                items_reused=0,
                reason_code=None,
                queued_at=stale_at,
                started_at=stale_at if initial_status == "running" else None,
                completed_at=None,
                created_at=stale_at,
                updated_at=stale_at,
            )
        )
        session.commit()

    resp = client.get("/api/onboarding/initial-run", headers=auth_headers(1))
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == expected_status
    assert body["reason_code"] == expected_reason
    if expected_status == "failed":
        assert body["completed_at"] is not None
        assert body["can_retry"] is True


@pytest.mark.parametrize(
    ("status_value", "reason_code", "expected_detail"),
    [
        ("not_started", None, "Повторный запуск недоступен для текущего статуса"),
        ("skipped", "no_active_sources", "Повторный запуск недоступен для текущего статуса"),
        ("queued", None, "Первичная синхронизация уже выполняется"),
        ("running", None, "Первичная синхронизация уже выполняется"),
        ("completed", None, "Первичная синхронизация уже завершена"),
        (
            "completed_with_warnings",
            "partial_source_failure",
            "Первичная синхронизация уже завершена",
        ),
    ],
)
def test_retry_rejects_disallowed_statuses_with_409(
    env,
    status_value: str,
    reason_code: str | None,
    expected_detail: str,
):
    client, factory, dispatched = env
    if status_value != "not_started":
        now = _utc_now()
        with factory() as session:
            session.add(
                UserInitialRun(
                    user_id=1,
                    status=status_value,
                    generation=1,
                    manual_retry_count=0,
                    lock_retry_count=0,
                    sources_total=2,
                    sources_processed=0,
                    sources_failed=0,
                    items_collected=0,
                    items_analyzed=0,
                    items_reused=0,
                    reason_code=reason_code,
                    queued_at=now,
                    started_at=now if status_value == "running" else None,
                    completed_at=now if status_value not in ("queued", "running") else None,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.commit()

    resp = client.post("/api/onboarding/initial-run/retry", headers=auth_headers(1))
    assert resp.status_code == 409
    assert resp.json() == {"detail": expected_detail}
    assert dispatched == []


def test_retry_cap_enforced_at_two_attempts_and_increments_generation(env):
    client, factory, dispatched = env
    assert client.post("/api/onboarding/complete", headers=auth_headers(1)).status_code == 202

    def mark_failed(generation: int):
        with factory() as session:
            assert finalize_initial_run(
                session, 1, generation, status="failed", reason_code="all_sources_failed"
            )

    # Попытка 1 -> generation=2, manual_retries_used=1, remaining=1.
    mark_failed(1)
    r1 = client.post("/api/onboarding/initial-run/retry", headers=auth_headers(1))
    assert r1.status_code == 202
    assert r1.json()["generation"] == 2
    assert r1.json()["manual_retries_used"] == 1
    assert r1.json()["manual_retries_remaining"] == 1
    assert r1.json()["can_retry"] is False

    # Попытка 2 -> generation=3, manual_retries_used=2, remaining=0.
    mark_failed(2)
    r2 = client.post("/api/onboarding/initial-run/retry", headers=auth_headers(1))
    assert r2.status_code == 202
    assert r2.json()["generation"] == 3
    assert r2.json()["manual_retries_used"] == 2
    assert r2.json()["manual_retries_remaining"] == 0

    # После провала 2-й ручной попытки лимит исчерпан.
    mark_failed(3)
    status_after = client.get("/api/onboarding/initial-run", headers=auth_headers(1))
    assert status_after.status_code == 200
    assert status_after.json()["can_retry"] is False
    assert status_after.json()["manual_retries_remaining"] == 0

    r3 = client.post("/api/onboarding/initial-run/retry", headers=auth_headers(1))
    assert r3.status_code == 409
    assert r3.json() == {"detail": "Исчерпан лимит повторных попыток первичной синхронизации"}
    assert dispatched == [(1, 1), (1, 2), (1, 3)]


def test_retry_with_zero_active_sources_transitions_to_skipped(env):
    client, factory, dispatched = env
    now = _utc_now()
    with factory() as session:
        session.add(
            UserInitialRun(
                user_id=3,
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
                queued_at=now,
                completed_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()

    resp = client.post("/api/onboarding/initial-run/retry", headers=auth_headers(3))
    assert resp.status_code == 200
    assert resp.json()["status"] == "skipped"
    assert resp.json()["reason_code"] == "no_active_sources"
    assert dispatched == []


def test_retry_dispatch_failure_returns_200_failed(env):
    client, factory, _dispatched = env
    now = _utc_now()
    with factory() as session:
        session.add(
            UserInitialRun(
                user_id=1,
                status="failed",
                generation=1,
                manual_retry_count=0,
                lock_retry_count=0,
                sources_total=2,
                sources_processed=0,
                sources_failed=2,
                items_collected=0,
                items_analyzed=0,
                items_reused=0,
                reason_code="all_sources_failed",
                queued_at=now,
                completed_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()

    def fail_dispatch(_uid: int, _gen: int) -> str:
        raise ConnectionError("broker down secret-token")

    app.dependency_overrides[get_task_dispatcher] = lambda: fail_dispatch
    resp = client.post("/api/onboarding/initial-run/retry", headers=auth_headers(1))
    assert resp.status_code == 200
    assert resp.json()["status"] == "failed"
    assert resp.json()["reason_code"] == "dispatch_failed"
    assert resp.json()["generation"] == 2
    assert resp.json()["manual_retries_used"] == 1
    assert "secret-token" not in resp.text


def test_retry_on_stale_running_run_expires_and_requeues(env):
    client, factory, dispatched = env
    stale_at = _utc_now() - timedelta(seconds=650)
    with factory() as session:
        session.add(
            UserInitialRun(
                user_id=1,
                status="running",
                generation=1,
                manual_retry_count=0,
                lock_retry_count=0,
                sources_total=2,
                sources_processed=0,
                sources_failed=0,
                items_collected=0,
                items_analyzed=0,
                items_reused=0,
                reason_code=None,
                queued_at=stale_at,
                started_at=stale_at,
                completed_at=None,
                created_at=stale_at,
                updated_at=stale_at,
            )
        )
        session.commit()

    resp = client.post("/api/onboarding/initial-run/retry", headers=auth_headers(1))
    assert resp.status_code == 202
    assert resp.json()["status"] == "queued"
    assert resp.json()["generation"] == 2
    assert resp.json()["manual_retries_used"] == 1
    assert dispatched == [(1, 2)]


def test_worker_generation_fencing_and_terminal_lock_in(env):
    _client, factory, _dispatched = env
    with factory() as session:
        complete_onboarding(session, 1, dispatcher=lambda uid, gen: f"t-{uid}-{gen}")
        assert record_lock_retry(session, 1, 1, task_id="retry-1") == 1
        assert record_lock_retry(session, 1, 999) is None
        assert claim_running_generation(session, 1, 999) is False
        assert claim_running_generation(session, 1, 1, sources_total=2) is True
        assert touch_heartbeat(session, 1, 999, items_collected=99) is False
        assert touch_heartbeat(session, 1, 1, items_collected=5, sources_processed=2) is True
        assert (
            finalize_initial_run(
                session,
                1,
                999,
                status="failed",
                reason_code="internal_error",
            )
            is False
        )
        assert (
            finalize_initial_run(
                session,
                1,
                1,
                status="completed",
                items_collected=5,
                items_analyzed=3,
                items_reused=2,
            )
            is True
        )
        # Повторная запись поверх терминального completed запрещена.
        assert (
            finalize_initial_run(
                session,
                1,
                1,
                status="failed",
                reason_code="internal_error",
            )
            is False
        )
        with pytest.raises(ValueError):
            finalize_initial_run(
                session,
                1,
                1,
                status="failed",
                reason_code="raw sql error",  # type: ignore[arg-type]
            )
        status_resp = get_initial_run_status(session, 1)
        assert status_resp.status == "completed"
        assert status_resp.items_collected == 5
        assert status_resp.items_analyzed == 3
        assert status_resp.items_reused == 2


def test_messages_avoid_forbidden_glossary_terms():
    pairs = [
        ("queued", None),
        ("queued", "waiting_for_lock"),
        ("running", None),
        ("completed", None),
        ("completed_with_warnings", "partial_source_failure"),
        ("completed_with_warnings", "partial_ai_failure"),
        ("completed_with_warnings", "partial_enrichment_failure"),
        *(("failed", code) for code in ALLOWED_REASON_CODES),
    ]
    for status_value, reason in pairs:
        msg = resolve_initial_run_message(status_value, reason)  # type: ignore[arg-type]
        assert msg is not None
        low = msg.lower()
        assert "кластер" not in low
        assert "ранжирован" not in low


def test_dispatcher_called_without_open_db_transaction_on_complete_and_retry(env):
    client, factory, dispatched = env
    active_sessions: list[Session] = []
    tx_states: list[tuple[int, int, bool]] = []

    def tracking_db():
        with factory() as db:
            active_sessions.append(db)
            yield db

    def checking_dispatcher(user_id: int, generation: int) -> str:
        assert active_sessions, "session must be created by get_db"
        tx_states.append((user_id, generation, active_sessions[-1].in_transaction()))
        dispatched.append((user_id, generation))
        return f"task-{user_id}-gen-{generation}"

    app.dependency_overrides[get_db] = tracking_db
    app.dependency_overrides[get_task_dispatcher] = lambda: checking_dispatcher

    complete_resp = client.post("/api/onboarding/complete", headers=auth_headers(1))
    assert complete_resp.status_code == 202, complete_resp.text

    with factory() as session:
        assert finalize_initial_run(
            session, 1, 1, status="failed", reason_code="all_sources_failed"
        )

    retry_resp = client.post("/api/onboarding/initial-run/retry", headers=auth_headers(1))
    assert retry_resp.status_code == 202, retry_resp.text

    assert dispatched == [(1, 1), (1, 2)]
    assert tx_states == [(1, 1, False), (1, 2, False)]


def test_migration_0019_metadata_and_model_registered():
    assert "user_initial_runs" in Base.metadata.tables
    spec = importlib.util.spec_from_file_location("migration_0019", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "0019_user_initial_runs"
    assert module.down_revision == "0018_frontend_mvp_gaps"
    assert callable(module.upgrade)
    assert callable(module.downgrade)
