"""Integration tests for favorites folder_id support and migration 0017."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from tests.auth_helpers import auth_headers

_PG_URL = os.environ.get("ITD17_TEST_DATABASE_URL")
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REV_0016 = "0016_parser_images_and_comments"
_REV_0017 = "0017_cards_caption_folder"


@pytest.fixture
def sqlite_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users ("
                "  id INTEGER PRIMARY KEY,"
                "  email TEXT,"
                "  password_hash TEXT,"
                "  is_guest BOOLEAN NOT NULL DEFAULT 0,"
                "  last_active_at DATETIME,"
                "  guest_client_key_hash VARCHAR(64) UNIQUE,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  updated_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE sources ("
                "  id INTEGER PRIMARY KEY,"
                "  type TEXT NOT NULL,"
                "  name TEXT NOT NULL,"
                "  canonical_url TEXT NOT NULL,"
                "  external_id TEXT,"
                "  last_synced_at DATETIME,"
                "  created_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_sources ("
                "  id INTEGER PRIMARY KEY,"
                "  user_id INTEGER NOT NULL,"
                "  source_id INTEGER NOT NULL,"
                "  enabled BOOLEAN NOT NULL,"
                "  created_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE feed_items ("
                "  id INTEGER PRIMARY KEY,"
                "  source_id INTEGER NOT NULL,"
                "  external_id TEXT NOT NULL,"
                "  title TEXT,"
                "  body_text TEXT NOT NULL,"
                "  original_url TEXT NOT NULL,"
                "  author TEXT,"
                "  published_at DATETIME,"
                "  collected_at DATETIME,"
                "  raw_payload TEXT,"
                "  extracted_entities TEXT,"
                "  content_hash TEXT,"
                "  summary TEXT,"
                "  importance_score REAL,"
                "  ai_metadata TEXT,"
                "  processing_status TEXT DEFAULT 'normalized',"
                "  created_at DATETIME,"
                "  updated_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE content_clusters ("
                "  id INTEGER PRIMARY KEY,"
                "  title TEXT,"
                "  summary TEXT,"
                "  importance_score REAL,"
                "  ai_metadata TEXT,"
                "  created_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE cluster_items ("
                "  id INTEGER PRIMARY KEY,"
                "  cluster_id INTEGER NOT NULL,"
                "  feed_item_id INTEGER NOT NULL,"
                "  is_primary BOOLEAN NOT NULL DEFAULT 0"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE folders ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  user_id INTEGER NOT NULL REFERENCES users(id),"
                "  name TEXT NOT NULL,"
                "  description TEXT,"
                "  parent_id INTEGER REFERENCES folders(id),"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  updated_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE favorites ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
                "  target_type TEXT NOT NULL DEFAULT 'feed_item',"
                "  feed_item_id INTEGER REFERENCES feed_items(id) ON DELETE CASCADE,"
                "  cluster_id INTEGER REFERENCES content_clusters(id) ON DELETE CASCADE,"
                "  folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,"
                "  note TEXT,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE UNIQUE INDEX uq_favorites_user_feed "
                "ON favorites(user_id, target_type, feed_item_id) "
                "WHERE feed_item_id IS NOT NULL"
            )
        )
        conn.execute(
            text(
                "CREATE UNIQUE INDEX uq_favorites_user_cluster "
                "ON favorites(user_id, target_type, cluster_id) "
                "WHERE cluster_id IS NOT NULL"
            )
        )

        # Seed users, sources, items, and folders
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(1, 'u1@example.com', 'h1'), (2, 'u2@example.com', 'h2')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(1, 'habr', 'Habr / Python', 'https://habr.com')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES "
                "(1, 1, 1, 1), (2, 2, 1, 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feed_items "
                "(id, source_id, external_id, title, body_text, original_url, "
                "summary, processing_status, published_at) "
                "VALUES "
                "(10, 1, 'f10', 'FastAPI 0.115', 'Текст 10', 'https://habr.com/10', "
                "'Лид 10', 'processed', '2026-12-10 10:00:00'), "
                "(11, 1, 'f11', 'uv + duckdb', 'Текст 11', 'https://habr.com/11', "
                "'Лид 11', 'processed', '2026-12-10 11:00:00'), "
                "(12, 1, 'f12', 'Pydantic v2', 'Текст 12', 'https://habr.com/12', "
                "'Лид 12', 'processed', '2026-12-10 12:00:00')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO folders (id, user_id, name) VALUES "
                "(100, 1, 'Python'), "
                "(101, 1, 'Архитектура'), "
                "(200, 2, 'Чужая папка')"
            )
        )
    return engine


@pytest.fixture
def client(sqlite_engine):
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=sqlite_engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_post_favorites_with_without_and_invalid_folder(client) -> None:
    # 1. With owned folder_id -> 201 + folder_id + folder_name
    resp_with_folder = client.post(
        "/api/favorites",
        headers=auth_headers(1),
        json={
            "target_type": "feed_item",
            "target_id": 10,
            "folder_id": 100,
            "note": "Прочитать на выходных",
        },
    )
    assert resp_with_folder.status_code == 201, resp_with_folder.text
    data1 = resp_with_folder.json()
    assert data1["folder_id"] == 100
    assert data1["folder_name"] == "Python"
    assert data1["note"] == "Прочитать на выходных"

    # 2. Without folder_id -> 201 + folder_id is None
    resp_without_folder = client.post(
        "/api/favorites",
        headers=auth_headers(1),
        json={"target_type": "feed_item", "target_id": 11},
    )
    assert resp_without_folder.status_code == 201, resp_without_folder.text
    data2 = resp_without_folder.json()
    assert data2["folder_id"] is None
    assert data2["folder_name"] is None

    # 3. With another user's folder_id -> 404
    resp_foreign_folder = client.post(
        "/api/favorites",
        headers=auth_headers(1),
        json={"target_type": "feed_item", "target_id": 12, "folder_id": 200},
    )
    assert resp_foreign_folder.status_code == 404

    # 4. With non-existent folder_id -> 404
    resp_missing_folder = client.post(
        "/api/favorites",
        headers=auth_headers(1),
        json={"target_type": "feed_item", "target_id": 12, "folder_id": 99999},
    )
    assert resp_missing_folder.status_code == 404

    # GET /api/favorites returns folder_id and folder_name
    list_resp = client.get("/api/favorites", headers=auth_headers(1))
    assert list_resp.status_code == 200
    by_target = {item["target_id"]: item for item in list_resp.json()["items"]}
    assert by_target[10]["folder_id"] == 100
    assert by_target[10]["folder_name"] == "Python"
    assert by_target[11]["folder_id"] is None
    assert by_target[11]["folder_name"] is None
    assert 12 not in by_target


def test_patch_favorite_folder_and_note_preservation(client) -> None:
    created = client.post(
        "/api/favorites",
        headers=auth_headers(1),
        json={
            "target_type": "feed_item",
            "target_id": 10,
            "folder_id": 100,
            "note": "Исходная заметка",
        },
    )
    assert created.status_code == 201
    fav_id = created.json()["id"]

    # 1. Change folder_id -> note preserved
    patch_folder = client.patch(
        f"/api/favorites/{fav_id}",
        headers=auth_headers(1),
        json={"folder_id": 101},
    )
    assert patch_folder.status_code == 200, patch_folder.text
    assert patch_folder.json()["folder_id"] == 101
    assert patch_folder.json()["folder_name"] == "Архитектура"
    assert patch_folder.json()["note"] == "Исходная заметка"

    # 2. Change note -> folder_id preserved
    patch_note = client.patch(
        f"/api/favorites/{fav_id}",
        headers=auth_headers(1),
        json={"note": "Обновлённая заметка"},
    )
    assert patch_note.status_code == 200, patch_note.text
    assert patch_note.json()["note"] == "Обновлённая заметка"
    assert patch_note.json()["folder_id"] == 101
    assert patch_note.json()["folder_name"] == "Архитектура"

    # 3. Foreign folder_id -> 404 without altering record
    patch_foreign = client.patch(
        f"/api/favorites/{fav_id}",
        headers=auth_headers(1),
        json={"folder_id": 200, "note": "Не должно примениться"},
    )
    assert patch_foreign.status_code == 404

    current = client.get("/api/favorites", headers=auth_headers(1)).json()["items"][0]
    assert current["folder_id"] == 101
    assert current["note"] == "Обновлённая заметка"

    # 4. folder_id: null clears folder and preserves note
    patch_clear = client.patch(
        f"/api/favorites/{fav_id}",
        headers=auth_headers(1),
        json={"folder_id": None},
    )
    assert patch_clear.status_code == 200, patch_clear.text
    assert patch_clear.json()["folder_id"] is None
    assert patch_clear.json()["folder_name"] is None
    assert patch_clear.json()["note"] == "Обновлённая заметка"


def test_folder_delete_triggers_on_delete_set_null(sqlite_engine, client) -> None:
    created = client.post(
        "/api/favorites",
        headers=auth_headers(1),
        json={
            "target_type": "feed_item",
            "target_id": 10,
            "folder_id": 100,
            "note": "Важно",
        },
    )
    assert created.status_code == 201
    fav_id = created.json()["id"]

    with sqlite_engine.begin() as conn:
        conn.execute(text("DELETE FROM folders WHERE id = 100"))
        row = conn.execute(
            text("SELECT id, folder_id, note FROM favorites WHERE id = :id"),
            {"id": fav_id},
        ).mappings().one()
        assert row["id"] == fav_id
        assert row["folder_id"] is None
        assert row["note"] == "Важно"

    list_resp = client.get("/api/favorites", headers=auth_headers(1))
    assert list_resp.status_code == 200
    items = list_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == fav_id
    assert items[0]["folder_id"] is None
    assert items[0]["folder_name"] is None
    assert items[0]["note"] == "Важно"


def _alembic(url, command: str, revision: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = url.render_as_string(hide_password=False)
    return subprocess.run(
        [sys.executable, "-m", "alembic", command, revision],
        cwd=_BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.skipif(
    not _PG_URL,
    reason="Нужна отдельная тестовая PostgreSQL (ITD17_TEST_DATABASE_URL)",
)
def test_migration_0017_postgres_caption_and_favorite_folder() -> None:
    parent_url = make_url(_PG_URL)
    assert parent_url.database and parent_url.database.startswith("itd17_cluster_test")
    db_name = f"itd17_cluster_test_m0017_{uuid4().hex[:12]}"
    url = parent_url.set(database=db_name)
    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    engine = create_engine(url)
    try:
        up_0016 = _alembic(url, "upgrade", _REV_0016)
        assert up_0016.returncode == 0, up_0016.stderr

        with engine.begin() as conn:
            user_id = conn.execute(
                text(
                    "INSERT INTO users (email, password_hash) "
                    "VALUES ('m@test.ru', 'h') RETURNING id"
                )
            ).scalar_one()
            source_id = conn.execute(
                text(
                    "INSERT INTO sources (type, name, canonical_url, external_id) "
                    "VALUES ('habr', 'Habr', 'https://habr.com', 'habr_main') RETURNING id"
                )
            ).scalar_one()
            item_id = conn.execute(
                text(
                    "INSERT INTO feed_items (source_id, external_id, body_text, original_url) "
                    "VALUES (:sid, 'm1', 'body', 'https://habr.com/m1') RETURNING id"
                ),
                {"sid": source_id},
            ).scalar_one()
            folder_id = conn.execute(
                text(
                    "INSERT INTO folders (user_id, name) VALUES (:uid, 'Миграция') RETURNING id"
                ),
                {"uid": user_id},
            ).scalar_one()
            fav_id = conn.execute(
                text(
                    "INSERT INTO favorites (user_id, target_type, feed_item_id, note) "
                    "VALUES (:uid, 'feed_item', :iid, 'keep') RETURNING id"
                ),
                {"uid": user_id, "iid": item_id},
            ).scalar_one()

        up_0017 = _alembic(url, "upgrade", _REV_0017)
        assert up_0017.returncode == 0, up_0017.stderr

        inspector = inspect(engine)
        img_cols = {c["name"]: c for c in inspector.get_columns("feed_item_images")}
        fav_cols = {c["name"]: c for c in inspector.get_columns("favorites")}
        assert "caption" in img_cols and img_cols["caption"]["nullable"]
        assert "folder_id" in fav_cols and fav_cols["folder_id"]["nullable"]
        fks = inspector.get_foreign_keys("favorites")
        assert any(
            fk["referred_table"] == "folders"
            and fk["constrained_columns"] == ["folder_id"]
            and fk.get("options", {}).get("ondelete") == "SET NULL"
            for fk in fks
        )

        with engine.begin() as conn:
            conn.execute(
                text("UPDATE favorites SET folder_id = :fid WHERE id = :id"),
                {"fid": folder_id, "id": fav_id},
            )
            conn.execute(text("DELETE FROM folders WHERE id = :fid"), {"fid": folder_id})
            row = conn.execute(
                text("SELECT folder_id, note FROM favorites WHERE id = :id"),
                {"id": fav_id},
            ).mappings().one()
            assert row["folder_id"] is None
            assert row["note"] == "keep"

        down_0016 = _alembic(url, "downgrade", _REV_0016)
        assert down_0016.returncode == 0, down_0016.stderr
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{db_name}" WITH (FORCE)'))
        admin.dispose()
