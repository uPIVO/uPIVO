"""Тесты maintenance-очистки истёкших гостей и DELETE /api/auth/me для живого гостя."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.passwords import hash_password
from app.auth.tokens import issue_token
from app.core.config import Settings, get_settings
from app.db.introspect import clear_introspection_cache
from app.db.session import get_db
from app.main import app
from app.services.auth import cleanup_expired_guests
from app.workers import tasks
from app.workers.celery_app import GUEST_CLEANUP_TASK_KEY, GUEST_CLEANUP_TASK_NAME, celery_app

PERSONAL_TABLES = (
    "user_sources",
    "user_interests",
    "folders",
    "favorites",
    "feedback",
    "user_item_scores",
    "digests",
    "user_digest_settings",
    "user_initial_runs",
)
SHARED_TABLES = (
    "sources",
    "feed_items",
    "content_clusters",
    "community_opinion_summaries",
)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _build_full_sqlite_db():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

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
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE feed_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL REFERENCES sources(id),
            external_id TEXT NOT NULL,
            title TEXT,
            body_text TEXT NOT NULL,
            original_url TEXT NOT NULL,
            processing_status TEXT NOT NULL DEFAULT 'ready',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE content_clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            summary TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE community_opinion_summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_kind VARCHAR(16) NOT NULL,
            feed_item_id INTEGER REFERENCES feed_items(id) ON DELETE CASCADE,
            cluster_id INTEGER REFERENCES content_clusters(id) ON DELETE CASCADE,
            summary_text TEXT NOT NULL,
            comment_count INTEGER NOT NULL,
            input_fingerprint VARCHAR(64) NOT NULL
        )""",
        """CREATE TABLE user_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            source_id INTEGER NOT NULL REFERENCES sources(id),
            enabled BOOLEAN NOT NULL DEFAULT 1,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE user_interests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            text TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL,
            description TEXT,
            parent_id INTEGER REFERENCES folders(id),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE feed_item_folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_id INTEGER NOT NULL REFERENCES folders(id),
            feed_item_id INTEGER NOT NULL REFERENCES feed_items(id),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            target_type TEXT NOT NULL DEFAULT 'feed_item',
            feed_item_id INTEGER REFERENCES feed_items(id),
            cluster_id INTEGER REFERENCES content_clusters(id),
            folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            feed_item_id INTEGER REFERENCES feed_items(id),
            cluster_id INTEGER REFERENCES content_clusters(id),
            reaction TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE user_item_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            feed_item_id INTEGER REFERENCES feed_items(id),
            cluster_id INTEGER REFERENCES content_clusters(id),
            relevance_score REAL,
            rank_score REAL
        )""",
        """CREATE TABLE digests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            type TEXT NOT NULL DEFAULT 'general',
            title TEXT NOT NULL,
            summary_text TEXT NOT NULL,
            period_start DATETIME NOT NULL,
            period_end DATETIME NOT NULL,
            items_count INTEGER NOT NULL DEFAULT 0,
            items_snapshot JSON NOT NULL,
            folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE digest_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            digest_id INTEGER NOT NULL REFERENCES digests(id),
            feed_item_id INTEGER NOT NULL REFERENCES feed_items(id)
        )""",
        """CREATE TABLE user_digest_settings (
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            period_hours INTEGER NOT NULL DEFAULT 24,
            max_items INTEGER NOT NULL DEFAULT 15,
            default_type TEXT NOT NULL DEFAULT 'general',
            schedule_time TEXT NOT NULL DEFAULT '20:00'
        )""",
        """CREATE TABLE user_initial_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
            status VARCHAR(32) NOT NULL,
            generation INTEGER NOT NULL DEFAULT 1,
            manual_retry_count INTEGER NOT NULL DEFAULT 0,
            lock_retry_count INTEGER NOT NULL DEFAULT 0,
            sources_total INTEGER NOT NULL DEFAULT 1,
            sources_processed INTEGER NOT NULL DEFAULT 0,
            sources_failed INTEGER NOT NULL DEFAULT 0,
            items_collected INTEGER NOT NULL DEFAULT 0,
            items_analyzed INTEGER NOT NULL DEFAULT 0,
            items_reused INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
    )
    with engine.begin() as conn:
        for stmt in ddl:
            conn.execute(text(stmt))
    return engine, sessionmaker(bind=engine)


def _seed_shared_catalog(session) -> tuple[int, int, int]:
    session.execute(
        text(
            "INSERT INTO sources (type, name, canonical_url, external_id) "
            "VALUES ('telegram', 'PG News', 'https://t.me/pg_news', 'pg_news')"
        )
    )
    source_id = int(session.scalar(text("SELECT id FROM sources LIMIT 1")))
    session.execute(
        text(
            "INSERT INTO feed_items (source_id, external_id, title, body_text, original_url) "
            "VALUES (:sid, 'p1', 'Title', 'Body', 'https://t.me/pg_news/1')"
        ),
        {"sid": source_id},
    )
    item_id = int(session.scalar(text("SELECT id FROM feed_items LIMIT 1")))
    session.execute(
        text("INSERT INTO content_clusters (title, summary) VALUES ('C1', 'Summary')")
    )
    cluster_id = int(session.scalar(text("SELECT id FROM content_clusters LIMIT 1")))
    session.execute(
        text(
            "INSERT INTO community_opinion_summaries "
            "(target_kind, feed_item_id, summary_text, comment_count, input_fingerprint) "
            "VALUES ('feed_item', :iid, 'Consensus', 5, 'abc')"
        ),
        {"iid": item_id},
    )
    return source_id, item_id, cluster_id


def _seed_personal_layer(session, user_id: int, source_id: int, item_id: int) -> None:
    now = _utc_now()
    session.execute(
        text("INSERT INTO user_sources (user_id, source_id, enabled) VALUES (:uid, :sid, 1)"),
        {"uid": user_id, "sid": source_id},
    )
    session.execute(
        text("INSERT INTO user_interests (user_id, text) VALUES (:uid, 'databases')"),
        {"uid": user_id},
    )
    session.execute(
        text("INSERT INTO folders (user_id, name) VALUES (:uid, 'Root')"),
        {"uid": user_id},
    )
    root_folder_id = int(
        session.scalar(
            text("SELECT id FROM folders WHERE user_id = :uid LIMIT 1"),
            {"uid": user_id},
        )
    )
    session.execute(
        text("INSERT INTO folders (user_id, name, parent_id) VALUES (:uid, 'Child', :pid)"),
        {"uid": user_id, "pid": root_folder_id},
    )
    session.execute(
        text("INSERT INTO feed_item_folders (folder_id, feed_item_id) VALUES (:fid, :iid)"),
        {"fid": root_folder_id, "iid": item_id},
    )
    session.execute(
        text(
            "INSERT INTO favorites (user_id, target_type, feed_item_id, folder_id) "
            "VALUES (:uid, 'feed_item', :iid, :fid)"
        ),
        {"uid": user_id, "iid": item_id, "fid": root_folder_id},
    )
    session.execute(
        text(
            "INSERT INTO feedback (user_id, feed_item_id, reaction) "
            "VALUES (:uid, :iid, 'like')"
        ),
        {"uid": user_id, "iid": item_id},
    )
    session.execute(
        text(
            "INSERT INTO user_item_scores (user_id, feed_item_id, relevance_score, rank_score) "
            "VALUES (:uid, :iid, 0.8, 0.9)"
        ),
        {"uid": user_id, "iid": item_id},
    )
    session.execute(
        text(
            "INSERT INTO digests "
            "(user_id, type, title, summary_text, period_start, period_end, "
            "items_count, items_snapshot, folder_id) "
            "VALUES (:uid, 'general', 'Digest', 'Text', :now, :now, 1, '[]', :fid)"
        ),
        {"uid": user_id, "now": now, "fid": root_folder_id},
    )
    digest_id = int(
        session.scalar(
            text("SELECT id FROM digests WHERE user_id = :uid LIMIT 1"),
            {"uid": user_id},
        )
    )
    session.execute(
        text("INSERT INTO digest_items (digest_id, feed_item_id) VALUES (:did, :iid)"),
        {"did": digest_id, "iid": item_id},
    )
    session.execute(
        text("INSERT INTO user_digest_settings (user_id) VALUES (:uid)"),
        {"uid": user_id},
    )
    session.execute(
        text("INSERT INTO user_initial_runs (user_id, status) VALUES (:uid, 'completed')"),
        {"uid": user_id},
    )


def test_cleanup_expired_guests_removes_personal_layer_only():
    engine, factory = _build_full_sqlite_db()
    now = _utc_now()
    try:
        with factory() as session:
            source_id, item_id, _cluster_id = _seed_shared_catalog(session)
            # 1: expired guest (8 days inactive)
            session.execute(
                text(
                    "INSERT INTO users (id, is_guest, last_active_at, guest_client_key_hash) "
                    "VALUES (1, 1, :old, 'hash-expired')"
                ),
                {"old": now - timedelta(days=8)},
            )
            # 2: active guest (1 day inactive)
            session.execute(
                text(
                    "INSERT INTO users (id, is_guest, last_active_at, guest_client_key_hash) "
                    "VALUES (2, 1, :recent, 'hash-active')"
                ),
                {"recent": now - timedelta(days=1)},
            )
            # 3: registered/upgraded user
            session.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, is_guest, last_active_at) "
                    "VALUES (3, 'owner@example.com', :pw, 0, :old)"
                ),
                {"pw": hash_password("strong-pass"), "old": now - timedelta(days=30)},
            )
            for uid in (1, 2, 3):
                _seed_personal_layer(session, uid, source_id, item_id)
            session.commit()

        with factory() as session:
            summary = cleanup_expired_guests(session, retention_days=7, batch_size=100, now=now)

        assert summary == {"status": "completed", "checked": 1, "deleted": 1}

        with factory() as session:
            assert session.scalar(text("SELECT COUNT(*) FROM users WHERE id = 1")) == 0
            assert session.scalar(text("SELECT COUNT(*) FROM users WHERE id = 2")) == 1
            assert session.scalar(text("SELECT COUNT(*) FROM users WHERE id = 3")) == 1
            for table in PERSONAL_TABLES:
                assert session.scalar(
                    text(f"SELECT COUNT(*) FROM {table} WHERE user_id = 1")
                ) == 0
                assert session.scalar(
                    text(f"SELECT COUNT(*) FROM {table} WHERE user_id = 2")
                ) >= 1
                assert session.scalar(
                    text(f"SELECT COUNT(*) FROM {table} WHERE user_id = 3")
                ) >= 1
            assert session.scalar(text("SELECT COUNT(*) FROM feed_item_folders")) == 2
            assert session.scalar(text("SELECT COUNT(*) FROM digest_items")) == 2
            for shared_table in SHARED_TABLES:
                assert session.scalar(text(f"SELECT COUNT(*) FROM {shared_table}")) == 1
    finally:
        clear_introspection_cache(engine)
        engine.dispose()


def test_cleanup_expired_guests_task_skips_when_disabled_and_respects_batch_size(monkeypatch):
    engine, factory = _build_full_sqlite_db()
    now = _utc_now()
    try:
        with factory() as session:
            for idx in range(3):
                session.execute(
                    text(
                        "INSERT INTO users (is_guest, last_active_at, guest_client_key_hash) "
                        "VALUES (1, :old, :h)"
                    ),
                    {"old": now - timedelta(days=10 + idx), "h": f"hash-{idx}"},
                )
            session.commit()

        monkeypatch.setattr(
            tasks, "get_settings", lambda: Settings(guest_cleanup_enabled=False)
        )
        assert tasks.cleanup_expired_guests_task() == {"status": "skipped_disabled", "deleted": 0}

        monkeypatch.setattr(tasks, "_default_session_factory", lambda: factory)
        monkeypatch.setattr(
            tasks,
            "get_settings",
            lambda: Settings(
                guest_cleanup_enabled=True,
                guest_retention_days=7,
                guest_cleanup_batch_size=2,
            ),
        )
        result = tasks.cleanup_expired_guests_task()
        assert result == {"status": "completed", "checked": 2, "deleted": 2}
        with factory() as session:
            assert session.scalar(text("SELECT COUNT(*) FROM users")) == 1
    finally:
        clear_introspection_cache(engine)
        engine.dispose()


def test_cleanup_task_is_registered_and_never_imports_collectors_or_ai():
    assert GUEST_CLEANUP_TASK_NAME in celery_app.tasks
    assert GUEST_CLEANUP_TASK_KEY in celery_app.conf.beat_schedule

    tasks_path = Path(tasks.__file__)
    tree = ast.parse(tasks_path.read_text(encoding="utf-8"))
    func_node = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "cleanup_expired_guests_task"
    )
    imported_or_called = {
        node.id for node in ast.walk(func_node) if isinstance(node, ast.Name)
    } | {
        alias.name
        for node in ast.walk(func_node)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    forbidden = {
        "run_shared_pipeline",
        "run_onboarding_initial_run",
        "collect_for_user",
        "sync_sources",
        "run_common_analysis",
    }
    assert imported_or_called.isdisjoint(forbidden)


def test_delete_me_removes_live_guest_personal_layer_and_clears_cookie():
    engine, factory = _build_full_sqlite_db()
    now = _utc_now()
    try:
        with factory() as session:
            source_id, item_id, _cluster_id = _seed_shared_catalog(session)
            session.execute(
                text(
                    "INSERT INTO users (id, is_guest, last_active_at, guest_client_key_hash) "
                    "VALUES (10, 1, :now, 'hash-self')"
                ),
                {"now": now},
            )
            _seed_personal_layer(session, 10, source_id, item_id)
            session.commit()

        def override_db():
            with factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        with TestClient(app) as client:
            settings = get_settings()
            token = issue_token(
                user_id=10,
                secret=settings.auth_token_secret.get_secret_value(),
                ttl_seconds=3600,
            )
            client.cookies.set(settings.auth_cookie_name, token)
            resp = client.delete("/api/auth/me")
            assert resp.status_code == 204
            assert "Max-Age=0" in resp.headers["set-cookie"]

        with factory() as session:
            assert session.scalar(text("SELECT COUNT(*) FROM users WHERE id = 10")) == 0
            for table in PERSONAL_TABLES:
                assert session.scalar(text(f"SELECT COUNT(*) FROM {table}")) == 0
            for shared_table in SHARED_TABLES:
                assert session.scalar(text(f"SELECT COUNT(*) FROM {shared_table}")) == 1
    finally:
        app.dependency_overrides.clear()
        clear_introspection_cache(engine)
        engine.dispose()
