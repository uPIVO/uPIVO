import json
from datetime import datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from tests.auth_helpers import UserClient as TestClient


@pytest.fixture
def sqlite_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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
                "  processing_status TEXT DEFAULT 'pending',"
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
                "CREATE TABLE user_item_scores ("
                "  id INTEGER PRIMARY KEY,"
                "  user_id INTEGER NOT NULL,"
                "  feed_item_id INTEGER,"
                "  cluster_id INTEGER,"
                "  relevance_score REAL,"
                "  rank_score REAL,"
                "  reason TEXT,"
                "  calculated_at DATETIME,"
                "  analysis_metadata TEXT"
                ")"
            )
        )

        # Users
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(1, 'u1@test.com', 'h1'), (2, 'u2@test.com', 'h2')"
            )
        )

        # Sources
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(1, 'habr', 'Habr Python', 'https://habr.com'), "
                "(2, 'reddit', 'r/games', 'https://reddit.com/r/games')"
            )
        )

        # User subscriptions
        conn.execute(
            text(
                "INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES "
                "(1, 1, 1, 1), "  # user 1 -> Habr
                "(2, 2, 2, 1)"  # user 2 -> Reddit
            )
        )

        # Feed items
        now = datetime(2026, 10, 16, 14, 0).isoformat()
        payload_habr = json.dumps({"tags": ["python", "ai"], "hubs": ["Разработка"]})
        payload_reddit = json.dumps({"tags": ["игры", "steam"], "hubs": []})

        conn.execute(
            text(
                "INSERT INTO feed_items ("
                "  id, source_id, external_id, title, body_text, original_url, "
                "published_at, collected_at, summary, raw_payload"
                ") VALUES "
                "  (101, 1, 'habr:1', 'Новая версия Python вышла', "
                "'Текст про релиз Python...', 'https://habr.com/101', :pub1, :col1, "
                "'Краткая сводка: вышел Python с улучшениями.', :p_habr), "
                "  (102, 2, 'reddit:1', 'Новые игры 2026 года и анонсы', "
                "'Полный текст про игры осени 2026 года...', 'https://reddit.com/102', "
                ":pub2, :col2, 'Краткая сводка: анонсы игр осени 2026 года.', :p_red)"
            ),
            {
                "pub1": now,
                "col1": now,
                "p_habr": payload_habr,
                "pub2": now,
                "col2": now,
                "p_red": payload_reddit,
            },
        )
        conn.execute(text("UPDATE feed_items SET processing_status = 'normalized'"))

    yield engine
    engine.dispose()


@pytest.fixture
def client(sqlite_engine):
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=sqlite_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_personalized_feed_and_detail(client: TestClient):
    # 1. User 1 feed (only Habr items)
    res1 = client.get("/api/feed?user_id=1")
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["total"] == 1
    post1 = data1["items"][0]
    assert post1["title"] == "Новая версия Python вышла"
    # AI Саммари
    assert post1["summary"] == "Краткая сводка: вышел Python с улучшениями."
    assert post1["source"]["type"] == "habr"
    assert post1["original_url"] == "https://habr.com/101"

    # 2. User 2 feed (only Reddit items)
    res2 = client.get("/api/feed?user_id=2")
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["total"] == 1
    post2 = data2["items"][0]
    assert post2["title"] == "Новые игры 2026 года и анонсы"
    assert post2["summary"] == "Краткая сводка: анонсы игр осени 2026 года."
    assert post2["source"]["type"] == "reddit"

    # 3. Фильтр по теме (topic="игры")
    res_topic = client.get("/api/feed?user_id=2&topic=игры")
    assert res_topic.status_code == 200
    assert res_topic.json()["total"] == 1

    # Фильтр по теме у юзера 1, где таких постов нет
    res_topic_empty = client.get("/api/feed?user_id=1&topic=игры")
    assert res_topic_empty.status_code == 200
    assert res_topic_empty.json()["total"] == 0

    # 4. Фильтр по источнику (source_type="habr")
    res_source = client.get("/api/feed?user_id=1&source_type=habr")
    assert res_source.status_code == 200
    assert res_source.json()["total"] == 1

    res_source_empty = client.get("/api/feed?user_id=1&source_type=reddit")
    assert res_source_empty.status_code == 200
    assert res_source_empty.json()["total"] == 0

    # 5. Развернутый пост (GET /api/feed/{item_id})
    res_detail = client.get("/api/feed/101?user_id=1")
    assert res_detail.status_code == 200
    detail = res_detail.json()
    assert detail["id"] == 101
    assert detail["body_text"] == "Текст про релиз Python..."
    assert "python" in detail["tags"]
    assert detail["original_url"] == "https://habr.com/101"

    # Несуществующий пост -> 404
    res_404 = client.get("/api/feed/99999?user_id=1")
    assert res_404.status_code == 404
    assert client.get("/api/feed/101?user_id=2").status_code == 404


def test_feed_excludes_pending_and_failed_items(client: TestClient, sqlite_engine):
    with sqlite_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO feed_items "
                "(id, source_id, external_id, title, body_text, original_url, "
                "processing_status, collected_at) VALUES "
                "(103, 1, 'pending', 'Pending', 'body', 'https://habr.com/103', "
                "'pending', CURRENT_TIMESTAMP), "
                "(104, 1, 'failed', 'Failed', 'body', 'https://habr.com/104', "
                "'failed', CURRENT_TIMESTAMP)"
            )
        )
    response = client.get("/api/feed?user_id=1")
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [101]
    assert client.get("/api/feed/103?user_id=1").status_code == 404
    assert client.get("/api/feed/104?user_id=1").status_code == 404


def test_feed_unknown_user_returns_401(client: TestClient):
    response = client.get("/api/feed?user_id=999")
    assert response.status_code == 401
    assert client.get("/api/feed/101?user_id=999").status_code == 401


def test_feed_cluster_deduplication_into_single_card(client: TestClient, sqlite_engine):
    """Multiple publications of the same story (ContentCluster) should be collapsed into 1 card."""
    with sqlite_engine.begin() as conn:
        # Create third source (Telegram) and subscribe user 1 to it as well
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(3, 'telegram', 'Python Channel', 'https://t.me/py_chan')"
            )
        )
        conn.execute(
            text("INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES (3, 1, 3, 1)")
        )

        # Insert second item about Python release from Telegram
        now = datetime(2026, 10, 16, 15, 0).isoformat()
        conn.execute(
            text(
                "INSERT INTO feed_items ("
                "  id, source_id, external_id, title, body_text, original_url, "
                "published_at, collected_at, summary, processing_status"
                ") VALUES "
                "  (105, 3, 'tg:105', 'Вышел релиз Python!', 'Пост в телеге про релиз...', "
                "'https://t.me/py_chan/105', :pub, :col, 'Телеграм саммари', 'normalized')"
            ),
            {"pub": now, "col": now},
        )

        # Create ContentCluster for the story
        conn.execute(
            text(
                "INSERT INTO content_clusters (id, title, summary, created_at) VALUES "
                "(1, 'Большой релиз Python 3.14', "
                "'Сводная выжимка: вышел релиз языка Python.', CURRENT_TIMESTAMP)"
            )
        )

        # Link both items (101 - Habr, 105 - Telegram) to cluster 1, with 101 as primary
        conn.execute(
            text(
                "INSERT INTO cluster_items (id, cluster_id, feed_item_id, is_primary) VALUES "
                "(1, 1, 101, 1), "
                "(2, 1, 105, 0)"
            )
        )

    # User 1 has access to both 101 and 105, but they are in the same cluster!
    res = client.get("/api/feed?user_id=1")
    assert res.status_code == 200
    data = res.json()

    # Total cards must be 1 instead of 2 separate cards!
    assert data["total"] == 1
    assert len(data["items"]) == 1

    card = data["items"][0]
    assert card["is_cluster"] is True
    assert card["cluster_id"] == 1
    assert card["title"] == "Большой релиз Python 3.14"
    assert card["summary"] == "Сводная выжимка: вышел релиз языка Python."
    assert card["items_count"] == 2
    # Verify related sources contains both sources
    source_names = {s["name"] for s in card["related_sources"]}
    assert source_names == {"Habr Python", "Python Channel"}

    # Detail view also reflects the cluster
    res_detail = client.get("/api/feed/101?user_id=1")
    assert res_detail.status_code == 200
    detail = res_detail.json()
    assert detail["is_cluster"] is True
    assert detail["cluster_id"] == 1
    assert detail["title"] == "Большой релиз Python 3.14"
    assert detail["summary"] == "Сводная выжимка: вышел релиз языка Python."
    assert detail["items_count"] == 2
    assert len(detail["related_items"]) == 2


def test_feed_ranking_by_user_scores_and_freshness(client, sqlite_engine):
    """
    Items with higher user relevance score and higher importance appear first,
    even if published slightly earlier than low-relevance items.
    """
    now = datetime(2026, 10, 20, 12, 0)
    with sqlite_engine.begin() as conn:
        # Reset feed items and insert:
        # Item 1: High relevance (0.9), High importance (9.0)
        # Item 2: Low relevance (0.1), Low importance (2.0), slightly newer
        conn.execute(text("DELETE FROM cluster_items"))
        conn.execute(text("DELETE FROM user_item_scores"))
        conn.execute(text("DELETE FROM feed_items"))

        pub_1 = (now).isoformat()
        pub_2 = (now).isoformat()

        conn.execute(
            text(
                "INSERT INTO feed_items (id, source_id, external_id, title, body_text, summary, "
                "original_url, published_at, collected_at, importance_score, processing_status) "
                "VALUES "
                "(201, 1, 'ext-201', 'High Rank Item', 'Important body', 'High rank summary', "
                "'https://habr.com/201', :pub1, :pub1, 9.0, 'normalized'), "
                "(202, 1, 'ext-202', 'Low Rank Item', 'Low body', 'Low rank summary', "
                "'https://habr.com/202', :pub2, :pub2, 2.0, 'normalized')"
            ),
            {"pub1": pub_1, "pub2": pub_2},
        )

        # Set user 1 score for 201 to 0.95, and 202 to 0.05
        conn.execute(
            text(
                "INSERT INTO user_item_scores (id, user_id, feed_item_id, relevance_score) "
                "VALUES (1, 1, 201, 0.95), (2, 1, 202, 0.05)"
            )
        )

    res = client.get("/api/feed?user_id=1")
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) == 2
    # Item 201 must be ranked higher than 202
    assert items[0]["id"] == 201
    assert items[1]["id"] == 202


def test_textless_telegram_item_hidden_from_feed_and_detail(client, sqlite_engine):
    now = datetime(2026, 10, 20, 12, 0).isoformat()
    with sqlite_engine.begin() as conn:
        conn.execute(text("DELETE FROM cluster_items"))
        conn.execute(text("DELETE FROM user_item_scores"))
        conn.execute(text("DELETE FROM feed_items"))
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(3, 'telegram', 'Python TG', 'https://t.me/python')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES "
                "(3, 1, 3, 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feed_items (id, source_id, external_id, title, body_text, summary, "
                "original_url, published_at, collected_at, importance_score, processing_status) "
                "VALUES "
                "(301, 3, 'message:301', NULL, '', 'Summary 301', 'https://t.me/python/301', "
                ":pub, :pub, 5.0, 'processed'), "
                "(302, 3, 'message:302', NULL, '  \n\t ', 'Summary 302', "
                "'https://t.me/python/302', :pub, :pub, 5.0, 'normalized'), "
                "(303, 3, 'message:303', NULL, 'Полноценный пост Telegram', 'Summary 303', "
                "'https://t.me/python/303', :pub, :pub, 5.0, 'normalized'), "
                "(304, 1, 'habr:304', 'Пустой Habr', '  \n\t ', 'Summary 304', "
                "'https://habr.com/304', :pub, :pub, 5.0, 'normalized')"
            ),
            {"pub": now},
        )

    res = client.get("/api/feed?user_id=1")
    assert res.status_code == 200
    returned_ids = {item["id"] for item in res.json()["items"]}
    assert returned_ids == {303, 304}

    assert client.get("/api/feed/301?user_id=1").status_code == 404
    assert client.get("/api/feed/302?user_id=1").status_code == 404
    assert client.get("/api/feed/303?user_id=1").status_code == 200
    assert client.get("/api/feed/304?user_id=1").status_code == 200
