"""Тесты единого правила видимости по наличию непустой AI-выжимки (`summary`).

Проверяет все четыре сервиса (`feed`, `feedback`, `favorites`, `digest`) и
совместимость SQL-предикатов с диалектами PostgreSQL и SQLite.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.feed_item import FeedItem
from app.services.visibility import (
    cluster_visible,
    content_unit_has_summary,
    feed_item_visible,
    standalone_feed_item_visible,
)
from tests.auth_helpers import UserClient as TestClient


def _create_schema(conn) -> None:
    conn.execute(
        text(
            "CREATE TABLE users ("
            "  id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT,"
            "  is_guest BOOLEAN NOT NULL DEFAULT 0, last_active_at DATETIME,"
            "  guest_client_key_hash VARCHAR(64) UNIQUE,"
            "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE sources ("
            "  id INTEGER PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL,"
            "  canonical_url TEXT NOT NULL, external_id TEXT,"
            "  last_synced_at DATETIME, created_at DATETIME"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE user_sources ("
            "  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,"
            "  source_id INTEGER NOT NULL, enabled BOOLEAN NOT NULL, created_at DATETIME"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE feed_items ("
            "  id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, external_id TEXT NOT NULL,"
            "  title TEXT, body_text TEXT NOT NULL, original_url TEXT NOT NULL, author TEXT,"
            "  published_at DATETIME, collected_at DATETIME, raw_payload TEXT,"
            "  extracted_entities TEXT, content_hash TEXT, summary TEXT,"
            "  importance_score REAL, ai_metadata TEXT, processing_status TEXT,"
            "  created_at DATETIME, updated_at DATETIME"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE content_clusters ("
            "  id INTEGER PRIMARY KEY, title TEXT, summary TEXT,"
            "  importance_score REAL, ai_metadata TEXT, created_at DATETIME"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE cluster_items ("
            "  id INTEGER PRIMARY KEY, cluster_id INTEGER NOT NULL,"
            "  feed_item_id INTEGER NOT NULL, is_primary BOOLEAN NOT NULL DEFAULT 0"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE user_item_scores ("
            "  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, feed_item_id INTEGER,"
            "  cluster_id INTEGER, relevance_score REAL, rank_score REAL, reason TEXT,"
            "  calculated_at DATETIME, analysis_metadata TEXT"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE feedback ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
            "  feed_item_id INTEGER, cluster_id INTEGER, reaction TEXT NOT NULL,"
            "  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME,"
            "  CONSTRAINT ck_feedback_exactly_one_target CHECK ("
            "    (feed_item_id IS NOT NULL AND cluster_id IS NULL) OR "
            "    (feed_item_id IS NULL AND cluster_id IS NOT NULL)),"
            "  CONSTRAINT uq_feedback_user_feed_item UNIQUE (user_id, feed_item_id),"
            "  CONSTRAINT uq_feedback_user_cluster UNIQUE (user_id, cluster_id)"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE favorites ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
            "  target_type TEXT NOT NULL, feed_item_id INTEGER, cluster_id INTEGER,"
            "  note TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE digests ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
            "  type TEXT NOT NULL DEFAULT 'general', title TEXT NOT NULL, topic TEXT,"
            "  summary_text TEXT NOT NULL, period_start DATETIME NOT NULL,"
            "  period_end DATETIME NOT NULL, items_count INTEGER NOT NULL DEFAULT 0,"
            "  items_snapshot JSON NOT NULL, is_favorite BOOLEAN NOT NULL DEFAULT 0,"
            "  created_at DATETIME"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE digest_items ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT, digest_id INTEGER NOT NULL,"
            "  feed_item_id INTEGER NOT NULL, included_updated_at DATETIME"
            ")"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE user_digest_settings ("
            "  user_id INTEGER PRIMARY KEY, period_hours INTEGER NOT NULL DEFAULT 24,"
            "  max_items INTEGER NOT NULL DEFAULT 15, created_at DATETIME, updated_at DATETIME"
            ")"
        )
    )


@pytest.fixture
def db_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    now = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1)

    with engine.begin() as conn:
        _create_schema(conn)
        conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (1, 'vis@test.local', 'h')")
        )
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(1, 'habr', 'Habr', 'https://habr.com'), "
                "(2, 'telegram', 'TG Channel', 'https://t.me/test_vis')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES "
                "(1, 1, 1, 1), (2, 1, 2, 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feed_items ("
                "id, source_id, external_id, title, body_text, summary, original_url, "
                "published_at, collected_at, processing_status) VALUES "
                # 1. Standalone NORMALIZED без summary -> скрыт
                "(101, 1, 'e101', 'Normalized без summary', 'Обычный текст 101', NULL, "
                "'https://habr.com/101', :now, :now, 'normalized'), "
                # 2. Standalone NORMALIZED с готовым summary (сбой importance) -> виден
                "(102, 1, 'e102', 'Normalized с summary', 'Обычный текст 102', "
                "'Готовая выжимка при сбое importance', 'https://habr.com/102', "
                ":now, :now, 'normalized'), "
                # 3. Standalone PROCESSED с пробельным summary -> скрыт
                "(103, 1, 'e103', 'Processed пробельный summary', 'Обычный текст 103', "
                "'  \n\t  ', 'https://habr.com/103', :now, :now, 'processed'), "
                # 4. Участники кластера 20 с FeedItem.summary IS NULL -> видимы через кластер
                "(201, 1, 'e201', 'Участник кластера 1', 'Текст участника 1', NULL, "
                "'https://habr.com/201', :now, :now, 'processed'), "
                "(202, 2, 'e202', 'Участник кластера 2', 'Текст участника 2', NULL, "
                "'https://t.me/test_vis/202', :now, :now, 'normalized'), "
                # 5. Участник кластера 30 (у участника есть summary, у кластера нет) -> скрыт
                "(301, 1, 'e301', 'Участник пустого кластера', 'Текст 301', "
                "'Индивидуальная выжимка участника', 'https://habr.com/301', "
                ":now, :now, 'processed'), "
                # 6. Textless Telegram с непустым summary -> скрыт
                "(401, 2, 'e401', NULL, '  \n\t ', 'Случайная выжимка на пустом TG-посте', "
                "'https://t.me/test_vis/401', :now, :now, 'processed')"
            ),
            {"now": now},
        )
        conn.execute(
            text(
                "INSERT INTO content_clusters (id, title, summary) VALUES "
                "(20, 'Инфоповод с выжимкой', 'Общая выжимка кластера 20'), "
                "(30, 'Инфоповод без выжимки', '   \n ')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO cluster_items (id, cluster_id, feed_item_id, is_primary) VALUES "
                "(1, 20, 201, 1), (2, 20, 202, 0), (3, 30, 301, 1)"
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
            yield client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_feed_list_and_detail_visibility_by_summary(db_env: TestClient) -> None:
    res = db_env.get("/api/feed?user_id=1")
    assert res.status_code == 200
    items = res.json()["items"]
    returned_keys = {
        ("cluster", item["cluster_id"]) if item["is_cluster"] else ("item", item["id"])
        for item in items
    }
    assert returned_keys == {("item", 102), ("cluster", 20)}

    cluster_card = next(item for item in items if item["is_cluster"])
    assert cluster_card["items_count"] == 2
    assert cluster_card["summary"] == "Общая выжимка кластера 20"

    assert db_env.get("/api/feed/101?user_id=1").status_code == 404
    assert db_env.get("/api/feed/103?user_id=1").status_code == 404
    assert db_env.get("/api/feed/301?user_id=1").status_code == 404
    assert db_env.get("/api/feed/401?user_id=1").status_code == 404

    assert db_env.get("/api/feed/102?user_id=1").status_code == 200

    detail = db_env.get("/api/feed/201?user_id=1")
    assert detail.status_code == 200
    body = detail.json()
    assert body["is_cluster"] is True
    assert body["cluster_id"] == 20
    assert body["items_count"] == 2
    assert {item["id"] for item in body["related_items"]} == {201, 202}


def test_feedback_visibility_by_summary(db_env: TestClient) -> None:
    def put(kind: str, unit_id: int) -> int:
        return db_env.put(
            f"/api/users/1/feedback/{kind}/{unit_id}",
            json={"reaction": "interested"},
        ).status_code

    assert put("feed_item", 102) == 201
    assert put("cluster", 20) == 201
    assert put("feed_item", 101) == 404
    assert put("feed_item", 103) == 404
    assert put("feed_item", 401) == 404
    assert put("cluster", 30) == 404


def test_favorites_visibility_by_summary(db_env: TestClient) -> None:
    def add(target_type: str, target_id: int) -> int:
        return db_env.post(
            "/api/favorites",
            json={"target_type": target_type, "target_id": target_id},
        ).status_code

    assert add("feed_item", 102) == 201
    assert add("feed_item", 201) == 201
    assert add("cluster", 20) == 201
    assert add("feed_item", 101) == 404
    assert add("feed_item", 103) == 404
    assert add("feed_item", 301) == 404
    assert add("feed_item", 401) == 404
    assert add("cluster", 30) == 404


def test_digest_visibility_by_summary(db_env: TestClient) -> None:
    res = db_env.post(
        "/api/digests/generate",
        json={"user_id": 1, "type": "general", "period_hours": 24},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["items_count"] == 2
    returned_keys = {
        ("cluster", item["cluster_id"]) if item["is_cluster"] else ("item", item["id"])
        for item in data["items"]
    }
    assert returned_keys == {("item", 102), ("cluster", 20)}
    cluster_card = next(item for item in data["items"] if item["is_cluster"])
    assert cluster_card["items_count"] == 2


def test_visibility_predicates_compile_for_postgres_and_sqlite() -> None:
    statements = [
        select(FeedItem.id)
        .outerjoin(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
        .outerjoin(ContentCluster, ContentCluster.id == ClusterItem.cluster_id)
        .where(feed_item_visible(1), content_unit_has_summary()),
        select(FeedItem.id).where(standalone_feed_item_visible(1)),
        select(ContentCluster.id).where(cluster_visible(1)),
    ]
    for dialect in (postgresql.dialect(), sqlite.dialect()):
        for stmt in statements:
            compiled = str(stmt.compile(dialect=dialect))
            assert "trim(" in compiled.lower()
            assert "replace(" in compiled.lower()
