"""API- и негативные контрактные тесты GET/POST /api/pipeline/manual-run."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.pipeline import get_manual_task_dispatcher
from app.auth.tokens import issue_token
from app.core.config import get_settings
from app.db.introspect import clear_introspection_cache
from app.db.session import get_db
from app.main import app
from app.models.user_initial_run import UserInitialRun
from app.models.user_manual_run import UserManualRun
from tests.auth_helpers import auth_headers

PIPELINE_ROUTES = [
    ("GET", "/api/pipeline/manual-run"),
    ("POST", "/api/pipeline/manual-run"),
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
                    updated_at DATETIME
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
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE user_manual_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    status VARCHAR(32) NOT NULL,
                    lock_retry_count INTEGER NOT NULL DEFAULT 0,
                    sources_total INTEGER NOT NULL DEFAULT 0,
                    sources_processed INTEGER NOT NULL DEFAULT 0,
                    sources_failed INTEGER NOT NULL DEFAULT 0,
                    items_collected INTEGER NOT NULL DEFAULT 0,
                    items_analyzed INTEGER NOT NULL DEFAULT 0,
                    items_reused INTEGER NOT NULL DEFAULT 0,
                    scores_updated INTEGER NOT NULL DEFAULT 0,
                    reason_code VARCHAR(64),
                    task_id VARCHAR(128),
                    queued_at DATETIME NOT NULL,
                    started_at DATETIME,
                    completed_at DATETIME,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE UNIQUE INDEX uq_user_manual_runs_one_active_per_user
                ON user_manual_runs (user_id)
                WHERE status IN ('queued', 'running')
                """
            )
        )


def _seed_users_and_sources(factory) -> None:
    now = _utc_now()
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO users (id, email, password_hash, is_guest) VALUES "
                "(1, 'alice@example.test', 'unused', 0), "
                "(2, 'bob@example.test', 'unused', 0), "
                "(3, 'empty@example.test', 'unused', 0)"
            )
        )
        session.execute(
            text(
                "INSERT INTO users "
                "(id, email, password_hash, is_guest, last_active_at, guest_client_key_hash) "
                "VALUES (4, NULL, NULL, 1, :last_active_at, 'guest-key-hash-4')"
            ),
            {"last_active_at": now},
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
                "(3, 10, 0), "
                "(4, 10, 1)"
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

    def fake_dispatcher(user_id: int, run_id: int) -> str:
        dispatched.append((user_id, run_id))
        return f"celery-manual-{user_id}-{run_id}"

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_manual_task_dispatcher] = lambda: fake_dispatcher
    try:
        with TestClient(app) as client:
            yield client, factory, dispatched
    finally:
        app.dependency_overrides.clear()
        clear_introspection_cache(engine)
        engine.dispose()


@pytest.mark.parametrize("method,url", PIPELINE_ROUTES)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-User-Id": "1"},
        {"Authorization": "Bearer 1"},
    ],
)
def test_manual_run_routes_reject_unauthenticated(env, method, url, headers) -> None:
    client, _factory, dispatched = env
    resp = client.request(method, url, headers=headers)
    assert resp.status_code == 401
    assert resp.json() == {"detail": "Not authenticated"}
    assert dispatched == []


@pytest.mark.parametrize("method,url", PIPELINE_ROUTES)
def test_manual_run_routes_reject_guest_workspace_with_403(env, method, url) -> None:
    client, factory, dispatched = env
    resp = client.request(method, url, headers=auth_headers(4))
    assert resp.status_code == 403
    assert resp.json() == {"detail": "Ручное обновление ленты доступно только после регистрации."}
    assert dispatched == []
    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM user_manual_runs")) == 0


@pytest.mark.parametrize("method,url", PIPELINE_ROUTES)
def test_manual_run_routes_fail_closed_on_bad_cookie_with_valid_bearer(env, method, url) -> None:
    client, _factory, dispatched = env
    secret = get_settings().auth_token_secret.get_secret_value()
    cookie_name = get_settings().auth_cookie_name
    expired = issue_token(user_id=1, secret=secret, ttl_seconds=1, now=0)
    for bad_cookie in ["invalid", expired, ""]:
        client.cookies.set(cookie_name, bad_cookie)
        resp = client.request(method, url, headers=auth_headers(1))
        assert resp.status_code == 401
    assert dispatched == []


def test_get_manual_run_initial_read_only_and_cross_user_isolation(env) -> None:
    client, factory, dispatched = env
    secret = get_settings().auth_token_secret.get_secret_value()
    cookie_name = get_settings().auth_cookie_name

    # До первого запуска last_run=None, таблица остаётся пустой.
    resp = client.get("/api/pipeline/manual-run", headers=auth_headers(1))
    assert resp.status_code == 200
    body = resp.json()
    assert body["can_run"] is True
    assert body["block_reason"] is None
    assert body["active_run_source"] is None
    assert body["cooldown_seconds"] == 900
    assert body["cooldown_until"] is None
    assert body["cooldown_remaining_seconds"] == 0
    assert body["daily_runs_used"] == 0
    assert body["daily_runs_limit"] == 10
    assert body["daily_runs_remaining"] == 10
    assert body["daily_quota_resets_at"].endswith("Z")
    assert body["last_run"] is None
    assert dispatched == []
    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM user_manual_runs")) == 0

    # Alice запускает обновление; параметр ?user_id=2 игнорируется.
    post_resp = client.post("/api/pipeline/manual-run?user_id=2", headers=auth_headers(1))
    assert post_resp.status_code == 202
    assert len(dispatched) == 1 and dispatched[0][0] == 1

    # Bob не видит запуск Alice.
    bob_resp = client.get("/api/pipeline/manual-run?user_id=1", headers=auth_headers(2))
    assert bob_resp.status_code == 200
    assert bob_resp.json()["last_run"] is None
    assert bob_resp.json()["can_run"] is True

    # При валидной cookie Alice и Bearer Bob побеждает cookie Alice.
    alice_cookie = issue_token(user_id=1, secret=secret, ttl_seconds=3600)
    client.cookies.set(cookie_name, alice_cookie)
    mixed = client.get("/api/pipeline/manual-run", headers=auth_headers(2))
    assert mixed.status_code == 200
    assert mixed.json()["last_run"] is not None
    assert mixed.json()["active_run_source"] == "manual"


def test_post_manual_run_202_omits_task_id_and_has_updates_tracks_scores(env) -> None:
    client, factory, dispatched = env
    resp = client.post("/api/pipeline/manual-run", headers=auth_headers(1))
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["can_run"] is False
    assert body["block_reason"] == "active_run"
    assert body["active_run_source"] == "manual"
    assert body["daily_runs_used"] == 1
    assert body["daily_runs_remaining"] == 9
    last = body["last_run"]
    assert last is not None
    assert last["status"] == "queued"
    assert last["is_active"] is True
    assert last["has_updates"] is False
    assert last["sources_total"] == 2
    assert last["scores_updated"] == 0
    assert "task_id" not in last
    assert "task_id" not in body
    assert last["queued_at"].endswith("Z")
    assert last["updated_at"].endswith("Z")
    assert dispatched == [(1, last["id"])]

    with factory() as session:
        row = session.get(UserManualRun, last["id"])
        assert row is not None
        assert row.task_id == f"celery-manual-1-{last['id']}"
        # Завершаем запуск только с пересчитанными персональными оценками (scores_updated > 0).
        row.status = "completed"
        row.scores_updated = 4
        row.completed_at = _utc_now()
        row.updated_at = row.completed_at
        session.commit()

    get_resp = client.get("/api/pipeline/manual-run", headers=auth_headers(1))
    assert get_resp.status_code == 200
    gbody = get_resp.json()
    assert gbody["last_run"]["has_updates"] is True
    assert gbody["last_run"]["scores_updated"] == 4
    assert gbody["block_reason"] == "cooldown"
    assert "task_id" not in gbody["last_run"]


def test_post_manual_run_dispatch_failed_returns_200_no_cooldown_and_counts_quota(env) -> None:
    client, _factory, _dispatched = env

    def broken_dispatcher(_user_id: int, _run_id: int) -> str:
        raise RuntimeError("redis://secret-pass@broker:6379 refused")

    app.dependency_overrides[get_manual_task_dispatcher] = lambda: broken_dispatcher
    resp = client.post("/api/pipeline/manual-run", headers=auth_headers(1))
    assert resp.status_code == 200
    body = resp.json()
    assert body["can_run"] is True
    assert body["cooldown_remaining_seconds"] == 0
    assert body["daily_runs_used"] == 1
    assert body["daily_runs_remaining"] == 9
    assert body["last_run"]["status"] == "failed"
    assert body["last_run"]["reason_code"] == "dispatch_failed"
    assert body["last_run"]["is_active"] is False
    assert "task_id" not in body["last_run"]
    assert "secret-pass" not in resp.text
    assert "broker" not in resp.text
    assert "RuntimeError" not in resp.text


def test_post_manual_run_409_conflicts_and_zero_cost_no_active_sources(env) -> None:
    client, factory, dispatched = env

    # no_active_sources -> 409 без расхода квоты.
    no_src = client.post("/api/pipeline/manual-run", headers=auth_headers(3))
    assert no_src.status_code == 409
    assert "Retry-After" not in no_src.headers
    no_src_body = no_src.json()
    assert no_src_body["code"] == "no_active_sources"
    assert no_src_body["block_reason"] == "no_active_sources"
    assert no_src_body["active_run_source"] is None
    assert no_src_body["retry_after_seconds"] is None
    assert no_src_body["daily_runs_used"] == 0
    assert no_src_body["daily_runs_remaining"] == 10
    assert dispatched == []

    # active_run (manual) -> 409.
    assert client.post("/api/pipeline/manual-run", headers=auth_headers(1)).status_code == 202
    dup = client.post("/api/pipeline/manual-run", headers=auth_headers(1))
    assert dup.status_code == 409
    dup_body = dup.json()
    assert dup_body["code"] == "active_run"
    assert dup_body["block_reason"] == "active_run"
    assert dup_body["active_run_source"] == "manual"
    assert dup_body["detail"] == "Обновление ленты уже выполняется."

    # active_run (onboarding) -> 409 с active_run_source="onboarding".
    now = _utc_now()
    with factory() as session:
        session.add(
            UserInitialRun(
                user_id=2,
                status="running",
                generation=1,
                queued_at=now,
                started_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
    ob = client.post("/api/pipeline/manual-run", headers=auth_headers(2))
    assert ob.status_code == 409
    ob_body = ob.json()
    assert ob_body["block_reason"] == "active_run"
    assert ob_body["active_run_source"] == "onboarding"
    assert ob_body["detail"] == "Первичная синхронизация ещё выполняется. Дождитесь её завершения."


def test_post_manual_run_429_cooldown_and_daily_limit_with_retry_after(env) -> None:
    client, factory, _dispatched = env
    now = _utc_now()

    # Cooldown -> 429 + Retry-After.
    with factory() as session:
        session.add(
            UserManualRun(
                user_id=1,
                status="completed",
                sources_total=2,
                sources_processed=2,
                queued_at=now - timedelta(minutes=2),
                completed_at=now - timedelta(minutes=1),
                created_at=now - timedelta(minutes=2),
                updated_at=now - timedelta(minutes=1),
            )
        )
        session.commit()

    cd = client.post("/api/pipeline/manual-run", headers=auth_headers(1))
    assert cd.status_code == 429
    retry_after = int(cd.headers["Retry-After"])
    assert 800 <= retry_after <= 900
    cd_body = cd.json()
    assert cd_body["code"] == "cooldown"
    assert cd_body["block_reason"] == "cooldown"
    assert cd_body["retry_after_seconds"] == retry_after
    assert cd_body["cooldown_until"].endswith("Z")

    # Daily limit (10) -> 429 + Retry-After до 00:00 UTC.
    with factory() as session:
        for _ in range(9):
            session.add(
                UserManualRun(
                    user_id=1,
                    status="failed",
                    reason_code="all_sources_failed",
                    sources_total=2,
                    queued_at=now - timedelta(seconds=30),
                    completed_at=now - timedelta(seconds=30),
                    created_at=now - timedelta(seconds=30),
                    updated_at=now - timedelta(seconds=30),
                )
            )
        session.commit()

    dl = client.post("/api/pipeline/manual-run", headers=auth_headers(1))
    assert dl.status_code == 429
    dl_retry_after = int(dl.headers["Retry-After"])
    assert dl_retry_after >= 1
    dl_body = dl.json()
    assert dl_body["code"] == "daily_limit"
    assert dl_body["block_reason"] == "daily_limit"
    assert dl_body["daily_runs_used"] == 10
    assert dl_body["daily_runs_remaining"] == 0
    assert dl_body["daily_quota_resets_at"].endswith("Z")
    assert dl_body["retry_after_seconds"] == dl_retry_after


def test_get_manual_run_does_not_mutate_stale_onboarding_and_expires_manual_only(env) -> None:
    client, factory, _dispatched = env
    stale_at = _utc_now() - timedelta(seconds=700)
    with factory() as session:
        session.add(
            UserInitialRun(
                user_id=1,
                status="running",
                generation=1,
                queued_at=stale_at,
                started_at=stale_at,
                created_at=stale_at,
                updated_at=stale_at,
            )
        )
        session.add(
            UserManualRun(
                user_id=1,
                status="running",
                sources_total=2,
                queued_at=stale_at,
                started_at=stale_at,
                created_at=stale_at,
                updated_at=stale_at,
            )
        )
        session.commit()

    resp = client.get("/api/pipeline/manual-run", headers=auth_headers(1))
    assert resp.status_code == 200
    body = resp.json()
    assert body["last_run"]["status"] == "failed"
    assert body["last_run"]["reason_code"] == "stalled_timeout"
    assert body["can_run"] is True

    with factory() as session:
        ob = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == 1))
        assert ob is not None
        assert ob.status == "running"
        assert ob.reason_code is None
        assert ob.completed_at is None


def test_manual_run_guest_unrestricted_mode_bypasses_cooldown_and_daily_limit(
    env, monkeypatch
) -> None:
    client, factory, dispatched = env
    now = _utc_now()

    # Создаём 10 завершённых запусков гостя сегодня, чтобы обычные cooldown и daily_limit сработали.
    with factory() as session:
        for _ in range(10):
            session.add(
                UserManualRun(
                    user_id=4,
                    status="completed",
                    sources_total=1,
                    sources_processed=1,
                    queued_at=now - timedelta(minutes=2),
                    completed_at=now - timedelta(seconds=10),
                    created_at=now - timedelta(minutes=2),
                    updated_at=now - timedelta(seconds=10),
                )
            )
        session.commit()

    # По умолчанию (guest_unrestricted_mode=False) гость получает 403.
    assert client.get("/api/pipeline/manual-run", headers=auth_headers(4)).status_code == 403
    assert client.post("/api/pipeline/manual-run", headers=auth_headers(4)).status_code == 403
    me_default = client.get("/api/auth/me", headers=auth_headers(4))
    assert me_default.json()["guest_unrestricted_mode"] is False

    monkeypatch.setenv("GUEST_UNRESTRICTED_MODE", "true")
    get_settings.cache_clear()
    try:
        # /api/auth/me отдаёт флаг guest_unrestricted_mode=True.
        me_resp = client.get("/api/auth/me", headers=auth_headers(4))
        assert me_resp.status_code == 200
        assert me_resp.json()["guest_unrestricted_mode"] is True

        # GET /api/pipeline/manual-run доступен гостю, cooldown и квота сняты.
        get_resp = client.get("/api/pipeline/manual-run", headers=auth_headers(4))
        assert get_resp.status_code == 200, get_resp.text
        gbody = get_resp.json()
        assert gbody["can_run"] is True
        assert gbody["block_reason"] is None
        assert gbody["cooldown_seconds"] == 0
        assert gbody["cooldown_until"] is None
        assert gbody["cooldown_remaining_seconds"] == 0
        assert gbody["daily_quota_resets_at"] is None
        assert gbody["daily_runs_limit"] >= 1
        assert gbody["daily_runs_remaining"] >= 0

        # Первый POST -> 202.
        post1 = client.post("/api/pipeline/manual-run", headers=auth_headers(4))
        assert post1.status_code == 202, post1.text
        run1_id = post1.json()["last_run"]["id"]
        assert post1.json()["daily_quota_resets_at"] is None
        assert dispatched == [(4, run1_id)]

        # Пока запуск активен — active_run всё равно возвращает 409.
        dup = client.post("/api/pipeline/manual-run", headers=auth_headers(4))
        assert dup.status_code == 409
        assert dup.json()["block_reason"] == "active_run"
        assert dup.json()["active_run_source"] == "manual"
        assert dup.json()["daily_quota_resets_at"] is None

        # Завершаем запуск прямо сейчас и тут же делаем второй POST -> снова 202 (без 429).
        with factory() as session:
            row = session.get(UserManualRun, run1_id)
            assert row is not None
            row.status = "completed"
            row.completed_at = _utc_now()
            row.updated_at = row.completed_at
            session.commit()

        post2 = client.post("/api/pipeline/manual-run", headers=auth_headers(4))
        assert post2.status_code == 202, post2.text
        run2_id = post2.json()["last_run"]["id"]
        assert run2_id != run1_id
        assert len(dispatched) == 2

        # Завершаем второй запуск и отключаем все источники гостя -> no_active_sources 409.
        with factory() as session:
            row2 = session.get(UserManualRun, run2_id)
            assert row2 is not None
            row2.status = "completed"
            row2.completed_at = _utc_now()
            row2.updated_at = row2.completed_at
            session.execute(text("UPDATE user_sources SET enabled = 0 WHERE user_id = 4"))
            session.commit()

        no_src = client.post("/api/pipeline/manual-run", headers=auth_headers(4))
        assert no_src.status_code == 409
        assert no_src.json()["block_reason"] == "no_active_sources"

        # Для зарегистрированного пользователя обычные лимиты cooldown сохраняются.
        with factory() as session:
            session.add(
                UserManualRun(
                    user_id=1,
                    status="completed",
                    sources_total=2,
                    sources_processed=2,
                    queued_at=now - timedelta(minutes=2),
                    completed_at=now - timedelta(seconds=10),
                    created_at=now - timedelta(minutes=2),
                    updated_at=now - timedelta(seconds=10),
                )
            )
            session.commit()

        reg_cd = client.post("/api/pipeline/manual-run", headers=auth_headers(1))
        assert reg_cd.status_code == 429
        assert reg_cd.json()["block_reason"] == "cooldown"
        assert reg_cd.json()["daily_quota_resets_at"].endswith("Z")

        # Для зарегистрированного пользователя дневной лимит (daily_limit) тоже сохраняется.
        with factory() as session:
            for _ in range(9):
                session.add(
                    UserManualRun(
                        user_id=1,
                        status="failed",
                        reason_code="all_sources_failed",
                        sources_total=2,
                        queued_at=now - timedelta(seconds=30),
                        completed_at=now - timedelta(seconds=30),
                        created_at=now - timedelta(seconds=30),
                        updated_at=now - timedelta(seconds=30),
                    )
                )
            session.commit()

        reg_dl = client.post("/api/pipeline/manual-run", headers=auth_headers(1))
        assert reg_dl.status_code == 429
        assert reg_dl.json()["block_reason"] == "daily_limit"
        assert reg_dl.json()["daily_runs_used"] == 10
        assert reg_dl.json()["daily_runs_remaining"] == 0
        assert reg_dl.json()["daily_quota_resets_at"].endswith("Z")
    finally:
        monkeypatch.delenv("GUEST_UNRESTRICTED_MODE", raising=False)
        get_settings.cache_clear()
