"""Тесты глобальной квоты (20 источников), batch-sync, grandfathering и guest-complete."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.tokens import issue_token
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app
from app.models.enums import SourceType
from app.schemas.catalog import SourceAttachRequest
from app.services.onboarding_initial_run import complete_guest_onboarding
from app.services.source_discovery.tokens import sign_candidate_token
from app.services.source_verification import ResolvedSourceIdentity
from app.services.user_sources import SourceQuotaExceededError, batch_sync_sources


def _make_sqlite_env():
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
        conn.execute(text("INSERT INTO users (id, email, is_guest) VALUES (1, 'u1@test.com', 0)"))
        conn.execute(text("INSERT INTO users (id, email, is_guest) VALUES (2, 'u2@test.com', 0)"))
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_active_sources(session_factory, user_id: int, count: int) -> list[int]:
    source_ids: list[int] = []
    with session_factory() as db:
        for i in range(1, count + 1):
            ext = f"sub_{user_id}_{i}"
            db.execute(
                text(
                    "INSERT INTO sources (type, name, canonical_url, external_id) "
                    "VALUES ('reddit', :name, :url, :ext)"
                ),
                {"name": f"r/{ext}", "url": f"https://www.reddit.com/r/{ext}", "ext": ext},
            )
            sid = db.execute(text("SELECT last_insert_rowid()")).scalar_one()
            source_ids.append(sid)
            db.execute(
                text(
                    "INSERT INTO user_sources (user_id, source_id, enabled) "
                    "VALUES (:uid, :sid, 1)"
                ),
                {"uid": user_id, "sid": sid},
            )
        db.commit()
    return source_ids


def _tok(external_id: str, *, scope: str = "public", secret: str) -> str:
    return sign_candidate_token(
        platform=SourceType.REDDIT,
        external_id=external_id,
        canonical_url=f"https://www.reddit.com/r/{external_id}",
        title=f"r/{external_id}",
        scope=scope,
        secret=secret,
    )


@pytest.fixture
def quota_api():
    engine, session_factory = _make_sqlite_env()

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        secret = get_settings().auth_token_secret.get_secret_value()
        headers_u1 = {
            "Authorization": f"Bearer {issue_token(user_id=1, secret=secret, ttl_seconds=3600)}"
        }
        headers_u2 = {
            "Authorization": f"Bearer {issue_token(user_id=2, secret=secret, ttl_seconds=3600)}"
        }
        yield TestClient(app), session_factory, secret, headers_u1, headers_u2
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_quota_endpoint_and_atomic_swap_at_20_of_20(quota_api) -> None:
    client, session_factory, secret, headers_u1, _ = quota_api
    source_ids = _seed_active_sources(session_factory, user_id=1, count=20)

    q_resp = client.get("/api/users/1/sources/quota", headers=headers_u1)
    assert q_resp.status_code == 200
    assert q_resp.json() == {"active_count": 20, "max_active": 20, "remaining": 0}

    # Попытка добавить 21-й без отключения -> 409 SOURCE_QUOTA_EXCEEDED
    fail = client.post(
        "/api/users/1/sources/batch-sync",
        json={"attach_tokens": [_tok("brandnew", secret=secret)], "detach_source_ids": []},
        headers=headers_u1,
    )
    assert fail.status_code == 409
    assert fail.json()["code"] == "SOURCE_QUOTA_EXCEEDED"

    # Атомарный swap 20/20: отключаем 1 старый + добавляем 1 новый -> 200 OK
    swap = client.post(
        "/api/users/1/sources/batch-sync",
        json={
            "attach_tokens": [_tok("brandnew", secret=secret)],
            "detach_source_ids": [source_ids[0]],
        },
        headers=headers_u1,
    )
    assert swap.status_code == 200
    data = swap.json()
    assert data["detached_ids"] == [source_ids[0]]
    assert len(data["attached"]) == 1
    assert data["active_count"] == 20
    assert data["max_active"] == 20


def test_grandfathered_user_over_20_can_detach_and_skip_existing_but_not_add_new(quota_api) -> None:
    client, session_factory, secret, headers_u1, _ = quota_api
    source_ids = _seed_active_sources(session_factory, user_id=1, count=23)

    q_resp = client.get("/api/users/1/sources/quota", headers=headers_u1)
    assert q_resp.status_code == 200
    assert q_resp.json() == {"active_count": 23, "max_active": 20, "remaining": 0}

    # Идемпотентная отправка уже активного источника проходит (net_new_count == 0)
    idem = client.post(
        "/api/users/1/sources/batch-sync",
        json={"attach_tokens": [_tok("sub_1_1", secret=secret)], "detach_source_ids": []},
        headers=headers_u1,
    )
    assert idem.status_code == 200
    assert idem.json()["skipped_existing"] == 1
    assert idem.json()["active_count"] == 23

    # Отключение проходит
    det = client.post(
        "/api/users/1/sources/batch-sync",
        json={"attach_tokens": [], "detach_source_ids": [source_ids[0]]},
        headers=headers_u1,
    )
    assert det.status_code == 200
    assert det.json()["active_count"] == 22

    # Добавление нового при 22/20 блокируется
    add_new = client.post(
        "/api/users/1/sources/batch-sync",
        json={"attach_tokens": [_tok("newchan", secret=secret)], "detach_source_ids": []},
        headers=headers_u1,
    )
    assert add_new.status_code == 409
    assert add_new.json()["code"] == "SOURCE_QUOTA_EXCEEDED"


def test_cross_user_token_rejected_with_400(quota_api) -> None:
    client, _sf, secret, _headers_u1, headers_u2 = quota_api
    user1_token = _tok("private_pick", scope="1", secret=secret)
    resp = client.post(
        "/api/users/2/sources/batch-sync",
        json={"attach_tokens": [user1_token], "detach_source_ids": []},
        headers=headers_u2,
    )
    assert resp.status_code == 400
    assert "устарел" in resp.json()["detail"].lower()


def test_reenable_disabled_source_respects_quota(quota_api) -> None:
    client, session_factory, _secret, headers_u1, _ = quota_api
    _seed_active_sources(session_factory, user_id=1, count=20)
    with session_factory() as db:
        db.execute(
            text(
                "INSERT INTO sources (type, name, canonical_url, external_id) "
                "VALUES ('reddit', 'r/disabled_sub', 'https://www.reddit.com/r/disabled_sub', "
                "'disabled_sub')"
            )
        )
        sid = db.execute(text("SELECT last_insert_rowid()")).scalar_one()
        db.execute(
            text("INSERT INTO user_sources (user_id, source_id, enabled) VALUES (1, :sid, 0)"),
            {"sid": sid},
        )
        db.commit()

    resp = client.patch(
        f"/api/users/1/sources/{sid}",
        json={"enabled": True},
        headers=headers_u1,
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "SOURCE_QUOTA_EXCEEDED"


def test_concurrent_batch_sync_enforces_quota(tmp_path, monkeypatch) -> None:
    import threading

    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from app.models.user import User
    from app.services import user_sources

    # Проверяем, что блокировка пользователя действительно генерирует FOR UPDATE в PostgreSQL.
    pg_sql = str(
        select(User.id).where(User.id == 1).with_for_update().compile(dialect=postgresql.dialect())
    )
    assert "FOR UPDATE" in pg_sql.upper()

    db_path = tmp_path / "race.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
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
        conn.execute(text("INSERT INTO users (id, email, is_guest) VALUES (1, 'u1@test.com', 0)"))

    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    _seed_active_sources(session_factory, user_id=1, count=19)
    secret = "a-very-strong-test-secret-key-at-least-32-chars"
    settings = Settings(max_active_sources_per_user=20)

    # SQLite игнорирует SELECT ... FOR UPDATE; сериализуем транзакции как в PostgreSQL.
    row_lock = threading.Lock()
    tls = threading.local()
    orig_lock = user_sources._lock_user_for_update

    def _serialized_lock(session, user_id):
        row_lock.acquire()
        tls.held = True
        return orig_lock(session, user_id)

    monkeypatch.setattr(user_sources, "_lock_user_for_update", _serialized_lock)

    def attempt(name: str) -> str:
        tls.held = False
        with session_factory() as db:
            try:
                batch_sync_sources(
                    db,
                    1,
                    attach_tokens=[_tok(name, secret=secret)],
                    detach_source_ids=[],
                    secret=secret,
                    settings=settings,
                )
                return "ok"
            except SourceQuotaExceededError:
                return "quota_exceeded"
            finally:
                if tls.held:
                    tls.held = False
                    row_lock.release()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, ["race_a", "race_b"]))
        assert sorted(results) == ["ok", "quota_exceeded"]
    finally:
        engine.dispose()


def test_guest_complete_enforces_quota(monkeypatch) -> None:
    engine, session_factory = _make_sqlite_env()

    def _fake_verify(parsed, actor):
        return ResolvedSourceIdentity(
            platform=parsed.platform,
            canonical_url=parsed.canonical_url,
            external_id=parsed.external_id,
            name=parsed.external_id,
        )

    monkeypatch.setattr(
        "app.services.onboarding_initial_run.verify_and_resolve_source",
        _fake_verify,
    )
    sources = [
        SourceAttachRequest(type=SourceType.REDDIT, url=f"https://www.reddit.com/r/sub{i}")
        for i in range(21)
    ]
    settings = Settings(max_active_sources_per_user=20)
    try:
        with session_factory() as db:
            with pytest.raises(SourceQuotaExceededError):
                complete_guest_onboarding(
                    db,
                    client_key="guest-key-1234567890",
                    sources=sources,
                    interests=[],
                    settings=settings,
                )
    finally:
        engine.dispose()
