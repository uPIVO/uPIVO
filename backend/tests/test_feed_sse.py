"""Контрактные и негативные тесты SSE-потоков ленты и гидрации enrichment из Redis."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import fastapi.sse as fastapi_sse
import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.tokens import issue_token
from app.core.config import get_settings
from app.core.redis import (
    enrichment_status_key,
    item_events_channel,
    set_async_redis_client_override,
    set_redis_client_override,
    user_events_channel,
)
from app.db.session import get_db
from app.main import app
from app.services.feed import FeedService, serialize_feed_card_for_user


def _make_token(user_id: int, ttl_seconds: int = 3600, *, now: int | None = None) -> str:
    return issue_token(
        user_id=user_id,
        secret=get_settings().auth_token_secret.get_secret_value(),
        ttl_seconds=ttl_seconds,
        now=now,
    )


def _cookie_header(value: str) -> dict[str, str]:
    return {"Cookie": f"{get_settings().auth_cookie_name}={value}"}


def _parse_sse_frames(raw_body: str) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    for block in raw_body.split("\n\n"):
        if not block.strip():
            continue
        event: str | None = None
        data_lines: list[str] = []
        comments: list[str] = []
        for line in block.split("\n"):
            if line.startswith(":"):
                comments.append(line[1:].lstrip(" "))
            elif line.startswith("event:"):
                event = line[len("event:") :].lstrip(" ")
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].lstrip(" "))
        frame: dict[str, Any] = {}
        if comments:
            frame["comments"] = comments
        if event is not None:
            frame["event"] = event
        if data_lines:
            frame["data"] = json.loads("\n".join(data_lines))
        frames.append(frame)
    return frames


class FakeSyncRedis:
    def __init__(
        self,
        initial: dict[str, str] | None = None,
        *,
        fail_on_get: bool = False,
    ) -> None:
        self.store: dict[str, str] = dict(initial or {})
        self.fail_on_get = fail_on_get

    def get(self, key: str) -> str | None:
        if self.fail_on_get:
            raise RedisConnectionError("Redis недоступен")
        return self.store.get(key)


class FakeAsyncPubSub:
    def __init__(
        self,
        messages: list[Any],
        events_log: list[str],
        *,
        fail_on_subscribe: bool = False,
        hold_after_messages: bool = False,
        idle_sleep_seconds: float = 0.0,
    ) -> None:
        self._queue: list[Any] = list(messages)
        self.events_log = events_log
        self.subscribed_channels: list[str] = []
        self.unsubscribed_channels: list[str] = []
        self.closed = False
        self.fail_on_subscribe = fail_on_subscribe
        self.hold_after_messages = hold_after_messages
        self.idle_sleep_seconds = idle_sleep_seconds

    async def subscribe(self, *channels: str) -> None:
        if self.fail_on_subscribe:
            self.events_log.append("subscribe_failed")
            raise RedisConnectionError("Redis Pub/Sub недоступен")
        self.subscribed_channels.extend(channels)
        self.events_log.append(f"subscribe:{','.join(channels)}")

    async def get_message(
        self,
        *,
        ignore_subscribe_messages: bool = True,
        timeout: float = 1.0,
    ) -> Any:
        _ = ignore_subscribe_messages
        if self._queue:
            item = self._queue.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        if self.hold_after_messages:
            await asyncio.sleep(timeout)
            return None
        if self.idle_sleep_seconds > 0:
            await asyncio.sleep(self.idle_sleep_seconds)
        return None

    async def unsubscribe(self, *channels: str) -> None:
        self.unsubscribed_channels.extend(channels)
        self.events_log.append(f"unsubscribe:{','.join(channels)}")

    async def aclose(self) -> None:
        self.closed = True
        self.events_log.append("pubsub_aclose")


class FakeAsyncRedis:
    def __init__(self, pubsub: FakeAsyncPubSub) -> None:
        self._pubsub = pubsub

    def pubsub(self) -> FakeAsyncPubSub:
        return self._pubsub


@pytest.fixture
def sqlite_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    now_iso = datetime(2026, 12, 22, 12, 0, tzinfo=UTC).isoformat()
    stale_guest_iso = (datetime.now(UTC) - timedelta(days=90)).replace(tzinfo=None).isoformat()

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
                "INSERT INTO users "
                "(id, email, password_hash, is_guest, last_active_at, created_at) "
                "VALUES "
                "(1, 'u1@test.com', 'h1', 0, NULL, :now), "
                "(2, 'u2@test.com', 'h2', 0, NULL, :now), "
                "(3, NULL, NULL, 1, :stale, :stale)"
            ),
            {"now": now_iso, "stale": stale_guest_iso},
        )
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(1, 'youtube', 'Fireship', 'https://youtube.com/@fireship'), "
                "(2, 'habr', 'Habr Python', 'https://habr.com'), "
                "(3, 'telegram', 'Disabled Chan', 'https://t.me/disabled')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES "
                "(1, 1, 1, 1), "
                "(2, 2, 2, 1), "
                "(3, 1, 3, 0), "
                "(4, 1, 2, 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feed_items ("
                "  id, source_id, external_id, title, body_text, original_url, author, "
                "  published_at, collected_at, summary, processing_status"
                ") VALUES "
                "(101, 1, 'yt:101', 'Заголовок новости', 'Полный текст видео...', "
                " 'https://youtube.com/watch?v=101', 'Fireship', :now, :now, "
                " 'Короткий связный лид в 1–2 предложения.', 'processed'), "
                "(102, 2, 'habr:102', 'Кластер Habr', 'Текст статьи Habr...', "
                " 'https://habr.com/102', 'Автор Habr', :now, :now, "
                " 'Саммари статьи Habr.', 'processed'), "
                "(103, 1, 'yt:103', 'Кластер YT', 'Текст видео YT...', "
                " 'https://youtube.com/watch?v=103', 'Fireship', :now, :now, "
                " 'Саммари видео YT.', 'processed'), "
                "(104, 3, 'tg:104', 'Выключенный источник', 'Текст...', "
                " 'https://t.me/disabled/104', 'Anon', :now, :now, "
                " 'Саммари.', 'processed'), "
                "(105, 1, 'yt:105', 'В ожидании', 'Текст...', "
                " 'https://youtube.com/watch?v=105', 'Fireship', :now, :now, "
                " NULL, 'pending'), "
                "(106, 1, 'yt:106', 'В обработке', 'Текст...', "
                " 'https://youtube.com/watch?v=106', 'Fireship', :now, :now, "
                " NULL, 'processing'), "
                "(107, 1, 'yt:107', 'Ошибка', 'Текст...', "
                " 'https://youtube.com/watch?v=107', 'Fireship', :now, :now, "
                " NULL, 'failed')"
            ),
            {"now": now_iso},
        )
        conn.execute(
            text(
                "INSERT INTO content_clusters (id, title, summary, created_at) VALUES "
                "(7, 'Общий инфоповод', 'Сводное саммари инфоповода.', :now)"
            ),
            {"now": now_iso},
        )
        conn.execute(
            text(
                "INSERT INTO cluster_items (id, cluster_id, feed_item_id, is_primary) VALUES "
                "(1, 7, 102, 1), "
                "(2, 7, 103, 0)"
            )
        )
        # Пользователь 2 подписан только на источник 2, убираем у пользователя 1 доступ к item 108
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(4, 'reddit', 'r/private', 'https://reddit.com/r/private')"
            )
        )
        conn.execute(
            text("INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES (5, 2, 4, 1)")
        )
        conn.execute(
            text(
                "INSERT INTO feed_items ("
                "  id, source_id, external_id, title, body_text, original_url, "
                "  published_at, collected_at, summary, processing_status"
                ") VALUES "
                "(108, 4, 'rd:108', 'Чужой пост', 'Текст...', "
                " 'https://reddit.com/108', :now, :now, 'Саммари.', 'processed')"
            ),
            {"now": now_iso},
        )

    yield engine
    engine.dispose()


@pytest.fixture
def env(sqlite_engine):
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=sqlite_engine)
    events_log: list[str] = []

    def override_get_db() -> Iterator[Session]:
        events_log.append("db_open")
        db = session_factory()
        try:
            yield db
        finally:
            db.close()
            events_log.append("db_close")

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client, session_factory, events_log
    finally:
        set_async_redis_client_override(None)
        set_redis_client_override(None)
        app.dependency_overrides.clear()


def _install_pubsub(
    events_log: list[str],
    messages: list[Any],
    *,
    fail_on_subscribe: bool = False,
    hold_after_messages: bool = False,
) -> FakeAsyncPubSub:
    pubsub = FakeAsyncPubSub(
        messages,
        events_log,
        fail_on_subscribe=fail_on_subscribe,
        hold_after_messages=hold_after_messages,
    )
    set_async_redis_client_override(FakeAsyncRedis(pubsub))
    return pubsub


def _envelope(event: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "message",
        "data": json.dumps({"event": event, "data": data}, ensure_ascii=False),
    }


def test_sse_fail_closed_auth_rejects_missing_invalid_and_expired_cookie(env):
    client, _, events_log = env
    _install_pubsub(events_log, [])
    valid_bearer = {"Authorization": f"Bearer {_make_token(1)}"}
    expired_token = _make_token(1, ttl_seconds=60, now=int(time.time()) - 3600)
    stale_guest_token = _make_token(3, ttl_seconds=3600)

    for path in ("/api/feed/stream", "/api/feed/101/events"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=_cookie_header("invalid")).status_code == 401
        # Наличие cookie (пустой, битой, просроченной) НЕ должно откатываться к валидному Bearer.
        assert client.get(path, headers={**_cookie_header(""), **valid_bearer}).status_code == 401
        assert (
            client.get(path, headers={**_cookie_header("bad"), **valid_bearer}).status_code == 401
        )
        assert (
            client.get(path, headers={**_cookie_header(expired_token), **valid_bearer}).status_code
            == 401
        )
        assert (
            client.get(
                path,
                headers={**_cookie_header(stale_guest_token), **valid_bearer},
            ).status_code
            == 401
        )

    assert not any(ev.startswith("subscribe:") for ev in events_log)


def test_sse_item_events_returns_404_for_invisible_items(env):
    client, _, events_log = env
    _install_pubsub(events_log, [])
    headers = _cookie_header(_make_token(1))

    for hidden_id in (99999, 108, 104, 105, 106, 107):
        res = client.get(f"/api/feed/{hidden_id}/events", headers=headers)
        assert res.status_code == 404

    assert not any(ev.startswith("subscribe:") for ev in events_log)


def test_sse_returns_503_when_redis_unavailable(env):
    client, _, events_log = env
    _install_pubsub(events_log, [], fail_on_subscribe=True)
    headers = _cookie_header(_make_token(1))

    for path in ("/api/feed/stream", "/api/feed/101/events"):
        res = client.get(path, headers=headers)
        assert res.status_code == 503
        assert res.json() == {"detail": "Поток обновлений временно недоступен"}


def test_sse_feed_stream_routing_headers_payloads_and_cleanup(env, monkeypatch):
    client, session_factory, events_log = env
    with session_factory() as db:
        card = serialize_feed_card_for_user(db, user_id=1, item_id=101)
    assert card is not None
    assert card["id"] == 101
    assert card["source"] == {"id": 1, "name": "Fireship", "type": "youtube"}
    assert card["is_cluster"] is False
    assert card["cluster_id"] is None
    assert card["items_count"] == 1
    assert card["related_sources"] == [{"id": 1, "name": "Fireship", "type": "youtube"}]
    assert card["preview_image"] is None

    card_ready_payload = {
        "run_kind": "onboarding",
        "run_id": 42,
        "generation": 1,
        "card": card,
        "progress": {
            "sources_total": 4,
            "sources_processed": 2,
            "sources_failed": 0,
            "items_collected": 9,
            "items_analyzed": 1,
            "items_reused": 0,
        },
    }
    run_status_payload = {
        "run_kind": "onboarding",
        "run_id": 42,
        "generation": 1,
        "status": "completed_with_warnings",
        "is_active": False,
        "reason_code": "partial_source_failure",
        "sources_total": 4,
        "sources_processed": 3,
        "sources_failed": 1,
        "items_collected": 14,
        "items_analyzed": 14,
        "items_reused": 0,
    }
    pubsub = _install_pubsub(
        events_log,
        [
            {"type": "subscribe", "data": 1},
            {"type": "message", "data": "{broken-json"},
            _envelope("card_ready", card_ready_payload),
            _envelope("run_status", run_status_payload),
        ],
    )

    # Закрываем поток штатным отключением клиента после выдачи всех сообщений из очереди.
    async def fake_is_disconnected(self) -> bool:
        return len(pubsub._queue) == 0

    monkeypatch.setattr("starlette.requests.Request.is_disconnected", fake_is_disconnected)
    user_channel = user_events_channel(1)

    with client.stream("GET", "/api/feed/stream", headers=_cookie_header(_make_token(1))) as res:
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        assert res.headers.get_list("cache-control") == ["no-cache, no-transform"]
        assert res.headers.get_list("x-accel-buffering") == ["no"]
        body = res.read().decode("utf-8")

    frames = _parse_sse_frames(body)
    assert len(frames) == 2
    assert frames[0] == {"event": "card_ready", "data": card_ready_payload}
    assert frames[1] == {"event": "run_status", "data": run_status_payload}

    assert pubsub.subscribed_channels == [user_channel]
    assert pubsub.unsubscribed_channels == [user_channel]
    assert pubsub.closed is True
    # Сессия БД должна закрыться строго ДО подписки на Redis и начала стриминга.
    assert events_log.index("db_close") < events_log.index(f"subscribe:{user_channel}")
    assert events_log.index(f"subscribe:{user_channel}") < events_log.index(
        f"unsubscribe:{user_channel}"
    )
    assert events_log.index(f"unsubscribe:{user_channel}") < events_log.index("pubsub_aclose")


def test_sse_item_events_subscribes_standalone_and_cluster_channels(env, monkeypatch):
    client, _, events_log = env
    item_enriched_payload = {
        "kind": "feed_item",
        "unit_id": 103,
        "media": "completed",
        "opinion": "pending",
        "images_count": 3,
        "has_opinion": False,
        "updated_at": "2026-12-22T14:05:18Z",
    }
    pubsub_cluster = _install_pubsub(
        events_log,
        [_envelope("item_enriched", item_enriched_payload)],
    )
    active_pubsub = pubsub_cluster

    async def fake_is_disconnected(self) -> bool:
        return len(active_pubsub._queue) == 0

    monkeypatch.setattr("starlette.requests.Request.is_disconnected", fake_is_disconnected)
    bearer = {"Authorization": f"Bearer {_make_token(1)}"}
    with client.stream("GET", "/api/feed/103/events", headers=bearer) as res:
        assert res.status_code == 200
        assert res.headers.get_list("cache-control") == ["no-cache, no-transform"]
        assert res.headers.get_list("x-accel-buffering") == ["no"]
        body = res.read().decode("utf-8")

    expected_channels = [
        item_events_channel("feed_item", 103),
        item_events_channel("cluster", 7),
    ]
    assert pubsub_cluster.subscribed_channels == expected_channels
    assert pubsub_cluster.unsubscribed_channels == expected_channels
    assert pubsub_cluster.closed is True
    assert _parse_sse_frames(body) == [{"event": "item_enriched", "data": item_enriched_payload}]

    events_log.clear()
    pubsub_single = _install_pubsub(events_log, [asyncio.CancelledError()])
    active_pubsub = pubsub_single
    # Проверка очистки при резкой отмене задачи (CancelledError) до первой итерации проверки флага.
    monkeypatch.setattr(
        "starlette.requests.Request.is_disconnected",
        lambda self: asyncio.sleep(0, result=False),
    )
    with client.stream("GET", "/api/feed/101/events", headers=bearer) as res:
        assert res.status_code == 200
        _ = res.read()
    assert pubsub_single.subscribed_channels == [item_events_channel("feed_item", 101)]
    assert pubsub_single.unsubscribed_channels == [item_events_channel("feed_item", 101)]
    assert pubsub_single.closed is True


def test_sse_emits_keepalive_ping_when_idle_and_cleans_up_on_disconnect(env, monkeypatch):
    client, _, events_log = env
    monkeypatch.setattr(fastapi_sse, "_PING_INTERVAL", 0.05)

    calls = 0

    async def fake_is_disconnected(self) -> bool:
        nonlocal calls
        calls += 1
        return calls >= 4

    monkeypatch.setattr("starlette.requests.Request.is_disconnected", fake_is_disconnected)

    pubsub = _install_pubsub(events_log, [], hold_after_messages=True)
    with client.stream("GET", "/api/feed/stream", headers=_cookie_header(_make_token(1))) as res:
        assert res.status_code == 200
        body = res.read().decode("utf-8")

    assert ": ping\n\n" in body
    assert pubsub.unsubscribed_channels == [user_events_channel(1)]
    assert pubsub.closed is True


def test_serialize_feed_card_and_detail_enrichment_hydration(env):
    client, session_factory, _ = env
    with session_factory() as db:
        # Невидимые / pending / чужие публикации -> None
        assert serialize_feed_card_for_user(db, user_id=1, item_id=108) is None
        assert serialize_feed_card_for_user(db, user_id=1, item_id=104) is None
        assert serialize_feed_card_for_user(db, user_id=1, item_id=105) is None
        assert serialize_feed_card_for_user(db, user_id=1, item_id=99999) is None

        cluster_card = serialize_feed_card_for_user(db, user_id=1, item_id=103)
        assert cluster_card is not None
        assert cluster_card["id"] == 102
        assert cluster_card["is_cluster"] is True
        assert cluster_card["cluster_id"] == 7
        assert cluster_card["title"] == "Общий инфоповод"
        assert cluster_card["summary"] == "Сводное саммари инфоповода."
        assert cluster_card["items_count"] == 2
        assert {s["name"] for s in cluster_card["related_sources"]} == {"Habr Python", "Fireship"}

    # 1. Ключ отсутствует -> idle/idle
    set_redis_client_override(FakeSyncRedis())
    with session_factory() as db:
        detail = FeedService(db).get_feed_item_detail(user_id=1, item_id=101)
    assert detail is not None
    assert detail.enrichment.model_dump() == {"media": "idle", "opinion": "idle"}

    # 2. Живые статусы из Redis (feed_item и cluster)
    set_redis_client_override(
        FakeSyncRedis(
            {
                enrichment_status_key("feed_item", 101): json.dumps(
                    {"media": "pending", "opinion": "completed"}
                ),
                enrichment_status_key("cluster", 7): json.dumps(
                    {"media": "completed", "opinion": "not_applicable"}
                ),
            }
        )
    )
    bearer = {"Authorization": f"Bearer {_make_token(1)}"}
    res_single = client.get("/api/feed/101?user_id=1", headers=bearer)
    assert res_single.status_code == 200
    assert res_single.json()["enrichment"] == {"media": "pending", "opinion": "completed"}

    res_cluster = client.get("/api/feed/103?user_id=1", headers=bearer)
    assert res_cluster.status_code == 200
    assert res_cluster.json()["enrichment"] == {"media": "completed", "opinion": "not_applicable"}

    # 3. Сбой Redis -> безопасный откат на idle/idle без 500
    set_redis_client_override(FakeSyncRedis(fail_on_get=True))
    res_fallback = client.get("/api/feed/101?user_id=1", headers=bearer)
    assert res_fallback.status_code == 200
    assert res_fallback.json()["enrichment"] == {"media": "idle", "opinion": "idle"}
