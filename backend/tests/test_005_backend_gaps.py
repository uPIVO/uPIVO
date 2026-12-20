"""Тесты новых и расширенных API Phase 1 (фича 005-figma-frontend-transfer)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.db.introspect import clear_introspection_cache
from app.db.session import get_db
from app.main import app


@pytest.fixture
def env(monkeypatch):
    """Изолированная SQLite БД со всеми таблицами и колонками миграции 0018."""
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    clear_introspection_cache()
    ddl = [
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at DATETIME,
            updated_at DATETIME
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
            created_at DATETIME
        )""",
        """CREATE TABLE user_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            source_id INTEGER NOT NULL,
            enabled BOOLEAN NOT NULL DEFAULT 1,
            created_at DATETIME,
            UNIQUE (user_id, source_id)
        )""",
        """CREATE TABLE feed_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL,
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
            processing_status TEXT NOT NULL,
            created_at DATETIME,
            updated_at DATETIME
        )""",
        """CREATE TABLE content_clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            summary TEXT,
            ai_metadata TEXT,
            importance_score REAL,
            created_at DATETIME,
            updated_at DATETIME
        )""",
        """CREATE TABLE cluster_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cluster_id INTEGER NOT NULL,
            feed_item_id INTEGER NOT NULL,
            is_primary BOOLEAN NOT NULL DEFAULT 0,
            created_at DATETIME
        )""",
        """CREATE TABLE folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT,
            parent_id INTEGER,
            created_at DATETIME,
            updated_at DATETIME
        )""",
        """CREATE TABLE feed_item_folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_id INTEGER NOT NULL,
            feed_item_id INTEGER NOT NULL,
            created_at DATETIME,
            UNIQUE (folder_id, feed_item_id)
        )""",
        """CREATE TABLE favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            target_type TEXT NOT NULL DEFAULT 'feed_item',
            feed_item_id INTEGER,
            cluster_id INTEGER,
            folder_id INTEGER,
            note TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, target_type, feed_item_id),
            UNIQUE (user_id, target_type, cluster_id)
        )""",
        """CREATE TABLE digests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            type TEXT NOT NULL DEFAULT 'general',
            title TEXT NOT NULL,
            topic TEXT,
            summary_text TEXT NOT NULL,
            period_start DATETIME NOT NULL,
            period_end DATETIME NOT NULL,
            items_count INTEGER NOT NULL DEFAULT 0,
            items_snapshot JSON NOT NULL,
            is_favorite BOOLEAN NOT NULL DEFAULT 0,
            folder_id INTEGER,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE digest_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            digest_id INTEGER NOT NULL,
            feed_item_id INTEGER NOT NULL,
            included_updated_at DATETIME
        )""",
        """CREATE TABLE user_digest_settings (
            user_id INTEGER PRIMARY KEY,
            period_hours INTEGER NOT NULL DEFAULT 24,
            max_items INTEGER NOT NULL DEFAULT 15,
            default_type TEXT NOT NULL DEFAULT 'general',
            schedule_time TEXT NOT NULL DEFAULT '20:00',
            source_ids JSON,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        )""",
        """CREATE TABLE user_interests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            normalized_text TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            target_type TEXT NOT NULL,
            feed_item_id INTEGER,
            cluster_id INTEGER,
            feedback_type TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE user_item_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            feed_item_id INTEGER,
            cluster_id INTEGER,
            relevance_score REAL,
            rank_score REAL,
            reason TEXT,
            calculated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            analysis_metadata TEXT
        )""",
    ]
    with engine.begin() as conn:
        for stmt in ddl:
            conn.execute(text(stmt))

    # Не запускаем реальный фоновый пересчёт релевантности в юнит-тестах.
    monkeypatch.setattr("app.services.user_sources._notify_source_activated", lambda *_: None)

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
            yield client, factory
    finally:
        app.dependency_overrides.clear()
        clear_introspection_cache(engine)
        engine.dispose()


def _register_and_login(
    client: TestClient, email: str, password: str = "StrongPass123"
) -> tuple[int, str]:
    reg = client.post("/api/auth/register", json={"email": email, "password": password})
    assert reg.status_code == 201, reg.text
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    data = login.json()
    return data["user_id"], data["token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_source(
    factory,
    *,
    source_type: str,
    name: str,
    canonical_url: str,
    external_id: str | None = None,
    sync_status: str = "active",
    last_error: str | None = None,
    last_synced_at: datetime | None = None,
    last_manual_check_at: datetime | None = None,
) -> int:
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO sources "
                "(type, name, canonical_url, external_id, sync_status, last_error, "
                "last_synced_at, last_manual_check_at, created_at) "
                "VALUES (:type, :name, :url, :ext, :status, :err, :synced, :checked, :now)"
            ),
            {
                "type": source_type,
                "name": name,
                "url": canonical_url,
                "ext": external_id,
                "status": sync_status,
                "err": last_error,
                "synced": last_synced_at,
                "checked": last_manual_check_at,
                "now": datetime.now(UTC).replace(tzinfo=None),
            },
        )
        session.commit()
        return session.scalar(
            text("SELECT id FROM sources WHERE canonical_url = :url"),
            {"url": canonical_url},
        )


def _link_user_source(factory, user_id: int, source_id: int, enabled: bool = True) -> None:
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO user_sources (user_id, source_id, enabled, created_at) "
                "VALUES (:uid, :sid, :enabled, :now)"
            ),
            {
                "uid": user_id,
                "sid": source_id,
                "enabled": enabled,
                "now": datetime.now(UTC).replace(tzinfo=None),
            },
        )
        session.commit()


def _seed_item(
    factory,
    *,
    source_id: int,
    external_id: str,
    title: str,
    body_text: str,
    summary: str | None = None,
    hours_ago: int = 1,
) -> int:
    now = datetime.now(UTC).replace(tzinfo=None)
    ts = now - timedelta(hours=hours_ago)
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO feed_items "
                "(source_id, external_id, title, body_text, original_url, published_at, "
                "collected_at, summary, processing_status, created_at, updated_at) "
                "VALUES (:sid, :ext, :title, :body, :url, :ts, :ts, :summary, "
                "'processed', :ts, :ts)"
            ),
            {
                "sid": source_id,
                "ext": external_id,
                "title": title,
                "body": body_text,
                "url": f"https://example.com/{external_id}",
                "ts": ts,
                "summary": summary,
            },
        )
        session.commit()
        return session.scalar(
            text("SELECT id FROM feed_items WHERE external_id = :ext"),
            {"ext": external_id},
        )


def _count(factory, table: str) -> int:
    with factory() as session:
        return int(session.scalar(text(f"SELECT count(*) FROM {table}")) or 0)


# --- 1. Auth: change-password & DELETE /api/auth/me ---


def test_change_password_happy_and_errors(env):
    client, _ = env
    _, token = _register_and_login(client, "pwd@example.com", "OldPass123")
    headers = _headers(token)

    # Без авторизации — 401
    client.cookies.clear()
    assert (
        client.post(
            "/api/auth/change-password",
            json={"current_password": "OldPass123", "new_password": "NewPass456"},
        ).status_code
        == 401
    )

    # Слишком короткий новый пароль — 422
    assert (
        client.post(
            "/api/auth/change-password",
            headers=headers,
            json={"current_password": "OldPass123", "new_password": "short"},
        ).status_code
        == 422
    )

    # Неверный текущий пароль — 400
    bad = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "WrongPassword", "new_password": "NewPass456"},
    )
    assert bad.status_code == 400
    assert bad.json()["detail"] == "Текущий пароль указан неверно"

    # Новый пароль совпадает с текущим — 400
    same = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "OldPass123", "new_password": "OldPass123"},
    )
    assert same.status_code == 400

    # Успешная смена — 204
    ok = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "OldPass123", "new_password": "NewPass456"},
    )
    assert ok.status_code == 204

    # Старый пароль больше не работает, новый — работает
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "pwd@example.com", "password": "OldPass123"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "pwd@example.com", "password": "NewPass456"},
        ).status_code
        == 200
    )


def test_delete_account_clears_personal_data_preserves_shared_and_invalidates_token(env):
    client, factory = env
    cookie_name = get_settings().auth_cookie_name
    user_id, token = _register_and_login(client, "bye@example.com")
    other_id, other_token = _register_and_login(client, "stay@example.com")

    source_id = _seed_source(
        factory,
        source_type="telegram",
        name="Shared TG",
        canonical_url="https://t.me/shared_tg",
    )
    item_id = _seed_item(
        factory,
        source_id=source_id,
        external_id="shared-1",
        title="Общая новость",
        body_text="Текст новости",
    )
    _link_user_source(factory, user_id, source_id)
    _link_user_source(factory, other_id, source_id)

    # Создаём личные данные для удаляемого пользователя: папку, вложенную папку, связь,
    # избранное, интерес, настройки и дайджест.
    headers = _headers(token)
    client.cookies.clear()
    parent = client.post(f"/api/users/{user_id}/topics", headers=headers, json={"name": "Parent"})
    assert parent.status_code == 201
    child = client.post(
        f"/api/users/{user_id}/topics",
        headers=headers,
        json={"name": "Child", "parent_id": parent.json()["id"]},
    )
    assert child.status_code == 201
    assert (
        client.post(
            f"/api/users/{user_id}/topics/{parent.json()['id']}/items",
            headers=headers,
            json={"feed_item_id": item_id},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/favorites",
            headers=headers,
            json={"target_type": "feed_item", "target_id": item_id},
        ).status_code
        == 201
    )
    assert (
        client.put(
            f"/api/digests/settings?user_id={user_id}",
            headers=headers,
            json={"period_hours": 48},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/digests/generate",
            headers=headers,
            json={"user_id": user_id, "type": "general"},
        ).status_code
        == 201
    )

    with factory() as session:
        session.execute(
            text(
                "INSERT INTO user_interests (user_id, text, normalized_text) "
                "VALUES (:uid, 'AI', 'ai')"
            ),
            {"uid": user_id},
        )
        session.execute(
            text(
                "INSERT INTO feedback (user_id, target_type, feed_item_id, feedback_type) "
                "VALUES (:uid, 'feed_item', :iid, 'interested')"
            ),
            {"uid": user_id, "iid": item_id},
        )
        session.execute(
            text(
                "INSERT INTO user_item_scores (user_id, feed_item_id, relevance_score) "
                "VALUES (:uid, :iid, 0.9)"
            ),
            {"uid": user_id, "iid": item_id},
        )
        session.commit()

    # Удаляем аккаунт через cookie-сессию
    del_resp = client.delete("/api/auth/me", headers=headers)
    assert del_resp.status_code == 204
    set_cookie = del_resp.headers.get("set-cookie", "")
    assert cookie_name in set_cookie
    assert "Max-Age=0" in set_cookie

    # Старый токен удалённого пользователя больше не работает -> 401
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert client.get(f"/api/users/{user_id}/sources", headers=headers).status_code == 401

    # Общие сущности и данные другого пользователя сохранились
    assert _count(factory, "sources") == 1
    assert _count(factory, "feed_items") == 1
    assert _count(factory, "users") == 1
    assert _count(factory, "user_sources") == 1
    assert _count(factory, "folders") == 0
    assert _count(factory, "feed_item_folders") == 0
    assert _count(factory, "favorites") == 0
    assert _count(factory, "digests") == 0
    assert _count(factory, "digest_items") == 0
    assert _count(factory, "user_digest_settings") == 0
    assert _count(factory, "user_interests") == 0
    assert _count(factory, "feedback") == 0
    assert _count(factory, "user_item_scores") == 0

    # Другой пользователь продолжает видеть общий пост
    other_feed = client.get(f"/api/feed?user_id={other_id}", headers=_headers(other_token))
    assert other_feed.status_code == 200
    assert other_feed.json()["total"] == 1


# --- 2. Feed: q, multi source_type, multi source_id ---


def test_feed_search_and_multi_filters_backward_compatible(env):
    client, factory = env
    user_id, token = _register_and_login(client, "feed@example.com")
    headers = _headers(token)
    client.cookies.clear()

    s_tg = _seed_source(
        factory, source_type="telegram", name="AI News TG", canonical_url="https://t.me/ainews"
    )
    s_habr = _seed_source(
        factory,
        source_type="habr",
        name="Habr Articles",
        canonical_url="https://habr.com/ru/rss/articles/",
        external_id="habr:articles",
    )
    s_reddit = _seed_source(
        factory,
        source_type="reddit",
        name="r/python",
        canonical_url="https://www.reddit.com/r/python/",
        external_id="python",
    )
    for sid in (s_tg, s_habr, s_reddit):
        _link_user_source(factory, user_id, sid)

    _seed_item(
        factory,
        source_id=s_tg,
        external_id="tg-1",
        title="Release Python 3.13",
        body_text="Details about free-threaded mode",
    )
    _seed_item(
        factory,
        source_id=s_habr,
        external_id="habr-1",
        title="PostgreSQL tuning guide",
        body_text="Indexes and vacuum",
    )
    _seed_item(
        factory,
        source_id=s_reddit,
        external_id="red-1",
        title="Asyncio patterns",
        body_text="Task groups in practice",
    )

    # Поиск q по названию источника
    by_source_name = client.get(f"/api/feed?user_id={user_id}&q=habr", headers=headers)
    assert by_source_name.status_code == 200
    assert by_source_name.json()["total"] == 1
    assert by_source_name.json()["items"][0]["source"]["id"] == s_habr

    # Поиск q по заголовку
    by_title = client.get(f"/api/feed?user_id={user_id}&q=python", headers=headers)
    assert by_title.status_code == 200
    # Совпадает и tg-1 (title), и red-1 (source name r/python)
    assert by_title.json()["total"] == 2

    # Одиночный source_type (обратная совместимость)
    single_type = client.get(f"/api/feed?user_id={user_id}&source_type=telegram", headers=headers)
    assert single_type.status_code == 200
    assert single_type.json()["total"] == 1

    # Несколько source_type
    multi_type = client.get(
        f"/api/feed?user_id={user_id}&source_type=habr&source_type=telegram",
        headers=headers,
    )
    assert multi_type.status_code == 200
    assert multi_type.json()["total"] == 2

    # Несколько source_id
    multi_id = client.get(
        f"/api/feed?user_id={user_id}&source_id={s_tg}&source_id={s_reddit}",
        headers=headers,
    )
    assert multi_id.status_code == 200
    assert multi_id.json()["total"] == 2

    # Некорректный source_id -> 422
    assert (
        client.get(f"/api/feed?user_id={user_id}&source_id=0", headers=headers).status_code == 422
    )


# --- 3. Digests: settings, source_ids filter, folder_id, delete ---


def test_digests_settings_generation_folder_and_delete(env):
    client, factory = env
    owner_id, owner_token = _register_and_login(client, "dig1@example.com")
    other_id, other_token = _register_and_login(client, "dig2@example.com")
    h_owner = _headers(owner_token)
    h_other = _headers(other_token)
    client.cookies.clear()

    s1 = _seed_source(factory, source_type="telegram", name="TG 1", canonical_url="https://t.me/s1")
    s2 = _seed_source(factory, source_type="telegram", name="TG 2", canonical_url="https://t.me/s2")
    _link_user_source(factory, owner_id, s1)
    _link_user_source(factory, owner_id, s2)
    _seed_item(factory, source_id=s1, external_id="d-1", title="First story", body_text="Text 1")
    _seed_item(factory, source_id=s2, external_id="d-2", title="Second story", body_text="Text 2")

    # Значения по умолчанию
    defaults = client.get(f"/api/digests/settings?user_id={owner_id}", headers=h_owner)
    assert defaults.status_code == 200
    assert defaults.json()["default_type"] == "general"
    assert defaults.json()["schedule_time"] == "20:00"
    assert defaults.json()["source_ids"] is None

    # Невалидные schedule_time / source_ids -> 422
    assert (
        client.put(
            f"/api/digests/settings?user_id={owner_id}",
            headers=h_owner,
            json={"schedule_time": "25:00"},
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/api/digests/settings?user_id={owner_id}",
            headers=h_owner,
            json={"source_ids": [0]},
        ).status_code
        == 422
    )

    # Сохраняем расширенные настройки с source_ids=[s1]
    updated = client.put(
        f"/api/digests/settings?user_id={owner_id}",
        headers=h_owner,
        json={
            "period_hours": 24,
            "max_items": 10,
            "default_type": "topic",
            "schedule_time": "08:30",
            "source_ids": [s1, s1],
        },
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["default_type"] == "topic"
    assert body["schedule_time"] == "08:30"
    assert body["source_ids"] == [s1]

    # Генерация без source_ids использует сохранённый settings.source_ids = [s1]
    gen1 = client.post(
        "/api/digests/generate",
        headers=h_owner,
        json={"user_id": owner_id, "type": "general"},
    )
    assert gen1.status_code == 201
    assert gen1.json()["items_count"] == 1
    assert gen1.json()["items"][0]["source"]["id"] == s1
    assert gen1.json()["folder_id"] is None
    digest_id = gen1.json()["id"]

    # Генерация с явным source_ids=[s2] переопределяет настройки
    gen2 = client.post(
        "/api/digests/generate",
        headers=h_owner,
        json={"user_id": owner_id, "type": "general", "source_ids": [s2]},
    )
    assert gen2.status_code == 201
    assert gen2.json()["items_count"] == 1
    assert gen2.json()["items"][0]["source"]["id"] == s2

    # Очистка source_ids через null
    cleared = client.put(
        f"/api/digests/settings?user_id={owner_id}",
        headers=h_owner,
        json={"source_ids": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["source_ids"] is None

    # Сохранение дайджеста в папку владельца + чужая папка -> 404
    folder_owner = client.post(
        f"/api/users/{owner_id}/topics", headers=h_owner, json={"name": "Неделя"}
    ).json()["id"]
    folder_other = client.post(
        f"/api/users/{other_id}/topics", headers=h_other, json={"name": "Чужая"}
    ).json()["id"]

    assert (
        client.patch(
            f"/api/digests/{digest_id}/favorite?user_id={owner_id}",
            headers=h_owner,
            json={"folder_id": folder_other},
        ).status_code
        == 404
    )

    fav_with_folder = client.patch(
        f"/api/digests/{digest_id}/favorite?user_id={owner_id}",
        headers=h_owner,
        json={"is_favorite": True, "folder_id": folder_owner},
    )
    assert fav_with_folder.status_code == 200
    assert fav_with_folder.json()["is_favorite"] is True
    assert fav_with_folder.json()["folder_id"] == folder_owner

    # list / detail возвращают folder_id
    detail = client.get(f"/api/digests/{digest_id}?user_id={owner_id}", headers=h_owner)
    assert detail.status_code == 200
    assert detail.json()["folder_id"] == folder_owner

    # Пустое тело toggle снимает избранное и очищает folder_id (обратная совместимость)
    toggled = client.patch(
        f"/api/digests/{digest_id}/favorite?user_id={owner_id}",
        headers=h_owner,
    )
    assert toggled.status_code == 200
    assert toggled.json()["is_favorite"] is False
    assert toggled.json()["folder_id"] is None

    # Чужой пользователь не может удалить дайджест
    assert (
        client.delete(f"/api/digests/{digest_id}?user_id={owner_id}", headers=h_other).status_code
        == 403
    )
    assert (
        client.delete(f"/api/digests/{digest_id}?user_id={other_id}", headers=h_other).status_code
        == 404
    )

    # Владелец удаляет дайджест
    assert (
        client.delete(f"/api/digests/{digest_id}?user_id={owner_id}", headers=h_owner).status_code
        == 204
    )
    assert (
        client.get(f"/api/digests/{digest_id}?user_id={owner_id}", headers=h_owner).status_code
        == 404
    )


# --- 4. Topics delete & Favorites folder filtering ---


def test_delete_topic_preserves_favorites_and_digests_and_filters_favorites(env):
    client, factory = env
    user_id, token = _register_and_login(client, "fav@example.com")
    other_id, other_token = _register_and_login(client, "fav2@example.com")
    headers = _headers(token)
    client.cookies.clear()

    sid = _seed_source(factory, source_type="telegram", name="TG", canonical_url="https://t.me/fv")
    _link_user_source(factory, user_id, sid)
    item1 = _seed_item(factory, source_id=sid, external_id="f-1", title="One", body_text="B1")
    item2 = _seed_item(factory, source_id=sid, external_id="f-2", title="Two", body_text="B2")

    folder_id = client.post(
        f"/api/users/{user_id}/topics", headers=headers, json={"name": "Архив"}
    ).json()["id"]

    # item1 — в папке, item2 — без папки
    assert (
        client.post(
            "/api/favorites",
            headers=headers,
            json={"target_type": "feed_item", "target_id": item1, "folder_id": folder_id},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/favorites",
            headers=headers,
            json={"target_type": "feed_item", "target_id": item2},
        ).status_code
        == 201
    )

    # Создаём дайджест и прикрепляем к той же папке
    digest_id = client.post(
        "/api/digests/generate",
        headers=headers,
        json={"user_id": user_id, "type": "general"},
    ).json()["id"]
    assert (
        client.patch(
            f"/api/digests/{digest_id}/favorite?user_id={user_id}",
            headers=headers,
            json={"folder_id": folder_id},
        ).status_code
        == 200
    )

    # Фильтрация GET /api/favorites
    in_folder = client.get(f"/api/favorites?folder_id={folder_id}", headers=headers)
    assert in_folder.status_code == 200
    assert in_folder.json()["total"] == 1
    assert in_folder.json()["items"][0]["target_id"] == item1

    without_folder = client.get("/api/favorites?without_folder=true", headers=headers)
    assert without_folder.status_code == 200
    assert without_folder.json()["total"] == 1
    assert without_folder.json()["items"][0]["target_id"] == item2

    assert (
        client.get(
            f"/api/favorites?folder_id={folder_id}&without_folder=true",
            headers=headers,
        ).status_code
        == 422
    )

    # Изоляция удаления папки
    assert (
        client.delete(
            f"/api/users/{user_id}/topics/{folder_id}",
            headers=_headers(other_token),
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/users/{other_id}/topics/{folder_id}",
            headers=_headers(other_token),
        ).status_code
        == 404
    )

    # Удаляем папку — избранное и дайджест остаются, но с folder_id=NULL
    assert (
        client.delete(f"/api/users/{user_id}/topics/{folder_id}", headers=headers).status_code
        == 204
    )
    all_favs = client.get("/api/favorites?without_folder=true", headers=headers)
    assert all_favs.status_code == 200
    assert all_favs.json()["total"] == 2
    detail = client.get(f"/api/digests/{digest_id}?user_id={user_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["is_favorite"] is True
    assert detail.json()["folder_id"] is None


# --- 5. Sources: preview, health, PATCH url/name/enabled, check 429 ---


def test_source_preview_update_and_manual_check_cooldown(env):
    client, factory = env
    user_id, token = _register_and_login(client, "src@example.com")
    headers = _headers(token)
    client.cookies.clear()

    # Без токена — 401
    assert (
        client.post("/api/sources/preview", json={"url": "https://t.me/habr_com"}).status_code
        == 401
    )

    # Предпросмотр нового Telegram-канала
    tg_prev = client.post(
        "/api/sources/preview",
        headers=headers,
        json={"url": "https://t.me/habr_com"},
    )
    assert tg_prev.status_code == 200
    assert tg_prev.json() == {
        "platform": "telegram",
        "canonical_url": "https://t.me/habr_com",
        "external_id": "habr_com",
        "name": "habr_com",
        "existing_source_id": None,
    }

    # Предпросмотр существующего источника возвращает его name и existing_source_id
    existing_id = _seed_source(
        factory,
        source_type="telegram",
        name="Habr Official",
        canonical_url="https://t.me/habr_com",
        sync_status="error",
        last_error="Канал временно недоступен",
    )
    tg_existing = client.post(
        "/api/sources/preview",
        headers=headers,
        json={"url": "@habr_com"},
    )
    assert tg_existing.status_code == 200
    assert tg_existing.json()["name"] == "Habr Official"
    assert tg_existing.json()["existing_source_id"] == existing_id

    # Habr, Reddit, YouTube preview
    habr_prev = client.post(
        "/api/sources/preview",
        headers=headers,
        json={"url": "https://habr.com/ru/articles/"},
    )
    assert habr_prev.status_code == 200
    assert habr_prev.json()["platform"] == "habr"
    assert habr_prev.json()["canonical_url"] == "https://habr.com/ru/rss/articles/"

    reddit_prev = client.post(
        "/api/sources/preview",
        headers=headers,
        json={"url": "https://www.reddit.com/r/MachineLearning/"},
    )
    assert reddit_prev.status_code == 200
    assert reddit_prev.json()["platform"] == "reddit"
    assert reddit_prev.json()["external_id"] == "machinelearning"

    yt_prev = client.post(
        "/api/sources/preview",
        headers=headers,
        json={"url": "https://www.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw"},
    )
    assert yt_prev.status_code == 200
    assert yt_prev.json()["platform"] == "youtube"
    assert yt_prev.json()["external_id"] == "UC_x5XG1OV2P6uZZ5FSM9Ttw"

    # Неподдерживаемая/некорректная ссылка -> 422
    bad_prev = client.post(
        "/api/sources/preview",
        headers=headers,
        json={"url": "https://example.com/blog"},
    )
    assert bad_prev.status_code == 422

    # Подключаем существующий сломанный источник и проверяем health-поля
    _link_user_source(factory, user_id, existing_id, enabled=True)
    listed = client.get(f"/api/users/{user_id}/sources", headers=headers)
    assert listed.status_code == 200
    src_row = listed.json()[0]
    assert src_row["status"] == "error"
    assert src_row["error_reason"] == "Канал временно недоступен"

    # Ручная проверка переводит error -> syncing и сбрасывает last_error
    checked = client.post(
        f"/api/users/{user_id}/sources/{existing_id}/check",
        headers=headers,
    )
    assert checked.status_code == 200
    assert checked.json()["status"] == "syncing"
    assert checked.json()["error_reason"] is None

    # Повторный запрос в пределах 60 сек -> 429 + Retry-After + retry_after_seconds
    limited = client.post(
        f"/api/users/{user_id}/sources/{existing_id}/check",
        headers=headers,
    )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1
    assert limited.json()["retry_after_seconds"] == int(limited.headers["Retry-After"])

    # Пустой PATCH -> 422
    assert (
        client.patch(
            f"/api/users/{user_id}/sources/{existing_id}",
            headers=headers,
            json={},
        ).status_code
        == 422
    )

    # Переименование + отключение переводит status -> disabled
    patched = client.patch(
        f"/api/users/{user_id}/sources/{existing_id}",
        headers=headers,
        json={"name": "Новое имя", "enabled": False},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Новое имя"
    assert patched.json()["enabled"] is False
    assert patched.json()["status"] == "disabled"

    # Замена URL на новый канал создаёт новый source со статусом syncing
    replaced = client.patch(
        f"/api/users/{user_id}/sources/{existing_id}",
        headers=headers,
        json={"url": "https://t.me/new_channel_xyz", "enabled": True},
    )
    assert replaced.status_code == 200
    new_source_id = replaced.json()["source_id"]
    assert new_source_id != existing_id
    assert replaced.json()["canonical_url"] == "https://t.me/new_channel_xyz"
    assert replaced.json()["status"] == "syncing"

    # Конфликт при замене URL на уже подключённый источник -> 409
    _link_user_source(factory, user_id, existing_id, enabled=True)
    conflict = client.patch(
        f"/api/users/{user_id}/sources/{new_source_id}",
        headers=headers,
        json={"url": "https://t.me/habr_com"},
    )
    assert conflict.status_code == 409
