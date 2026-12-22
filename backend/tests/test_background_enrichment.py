"""Интеграционные и негативные тесты фонового обогащения (010, US3: T023–T026)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.base import LLMError
from app.ai.dto import CommunityOpinionInput, CommunityOpinionResult
from app.connectors.base import RawComment, RawImageCandidate
from app.core.redis import (
    enrichment_status_key,
    item_events_channel,
    set_async_redis_client_override,
)
from app.models.community_opinion import CommunityOpinionSummary
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus, SourceType
from app.models.feed_item import FeedItem
from app.models.feed_item_image import FeedItemImage
from app.models.source import Source
from app.models.source_comment import SourceComment
from app.models.user import User
from app.models.user_initial_run import UserInitialRun
from app.models.user_manual_run import UserManualRun
from app.pipeline.personal_run import _make_enrichment_dispatch
from app.services import source_sync
from app.services.community_opinion import CommunityOpinionService
from app.services.media import download_image_bytes_async
from app.workers import tasks as worker_tasks
from app.workers.tasks import (
    ENRICH_CONTENT_UNIT_TASK_NAME,
    enrich_content_unit_task,
    run_content_unit_enrichment,
)

# Минимально валидный 1x1 PNG.
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00"
    b"\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _FakeAsyncRedis:
    """In-memory async Redis для проверки TTL-статусов и Pub/Sub."""

    def __init__(self) -> None:
        self.kv: dict[str, tuple[str, int | None]] = {}
        self.published: list[tuple[str, dict[str, Any]]] = []
        self.timeline: list[str] = []

    async def get(self, key: str) -> str | None:
        row = self.kv.get(key)
        return row[0] if row is not None else None

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.kv[key] = (value, ex)
        self.timeline.append(f"set:{key}:{json.loads(value)['media']}:{json.loads(value)['opinion']}")
        return True

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, json.loads(message)))
        self.timeline.append(f"publish:{channel}")
        return 1

    def decoded_status(self, key: str) -> dict[str, Any]:
        assert key in self.kv, f"Ключ {key} отсутствует в Redis"
        return json.loads(self.kv[key][0])

    def events_for(self, channel: str) -> list[dict[str, Any]]:
        return [payload for ch, payload in self.published if ch == channel]


class _FakeOpinionAdapter:
    """Тестовый LLM-адаптер для CommunityOpinionService."""

    def __init__(
        self,
        *,
        summary: str = "Пользователи хвалят скорость.",
        error: Exception | None = None,
    ) -> None:
        self.summary = summary
        self.error = error
        self.calls: list[CommunityOpinionInput] = []

    def community_opinion_fingerprint_for(self, opinion_input: CommunityOpinionInput) -> str:
        raw = f"{opinion_input.target_kind}:{opinion_input.target_id}:{len(opinion_input.comments)}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    async def summarize_community_opinion(
        self, opinion_input: CommunityOpinionInput
    ) -> CommunityOpinionResult:
        self.calls.append(opinion_input)
        if self.error is not None:
            raise self.error
        return CommunityOpinionResult(
            summary=self.summary,
            provider="test-provider",
            model="test-model",
            fingerprint=self.community_opinion_fingerprint_for(opinion_input),
        )


_SCHEMA_SQL = (
    "CREATE TABLE users ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "email TEXT UNIQUE, "
    "password_hash TEXT, "
    "is_guest BOOLEAN NOT NULL DEFAULT 0, "
    "last_active_at DATETIME, "
    "guest_client_key_hash VARCHAR(64) UNIQUE, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME)",
    "CREATE TABLE sources ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "type TEXT NOT NULL, "
    "name TEXT NOT NULL, "
    "canonical_url TEXT NOT NULL, "
    "external_id TEXT, "
    "last_synced_at DATETIME, "
    "created_at DATETIME)",
    "CREATE TABLE user_initial_runs ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL UNIQUE, "
    "status VARCHAR(32) NOT NULL, "
    "generation INTEGER NOT NULL DEFAULT 1, "
    "manual_retry_count INTEGER NOT NULL DEFAULT 0, "
    "lock_retry_count INTEGER NOT NULL DEFAULT 0, "
    "sources_total INTEGER NOT NULL DEFAULT 0, "
    "sources_processed INTEGER NOT NULL DEFAULT 0, "
    "sources_failed INTEGER NOT NULL DEFAULT 0, "
    "items_collected INTEGER NOT NULL DEFAULT 0, "
    "items_analyzed INTEGER NOT NULL DEFAULT 0, "
    "items_reused INTEGER NOT NULL DEFAULT 0, "
    "reason_code VARCHAR(64), "
    "task_id VARCHAR(128), "
    "queued_at DATETIME, "
    "started_at DATETIME, "
    "completed_at DATETIME, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE user_manual_runs ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, "
    "status VARCHAR(32) NOT NULL, "
    "lock_retry_count INTEGER NOT NULL DEFAULT 0, "
    "sources_total INTEGER NOT NULL DEFAULT 0, "
    "sources_processed INTEGER NOT NULL DEFAULT 0, "
    "sources_failed INTEGER NOT NULL DEFAULT 0, "
    "items_collected INTEGER NOT NULL DEFAULT 0, "
    "items_analyzed INTEGER NOT NULL DEFAULT 0, "
    "items_reused INTEGER NOT NULL DEFAULT 0, "
    "scores_updated INTEGER NOT NULL DEFAULT 0, "
    "reason_code VARCHAR(64), "
    "task_id VARCHAR(128), "
    "queued_at DATETIME, "
    "started_at DATETIME, "
    "completed_at DATETIME, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE feed_items ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "source_id INTEGER NOT NULL, "
    "external_id TEXT NOT NULL, "
    "title TEXT, "
    "body_text TEXT NOT NULL, "
    "original_url TEXT NOT NULL, "
    "author TEXT, "
    "published_at DATETIME, "
    "collected_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, "
    "raw_payload JSON, "
    "extracted_entities JSON, "
    "content_hash TEXT, "
    "summary TEXT, "
    "importance_score REAL, "
    "ai_metadata JSON, "
    "processing_status VARCHAR(32) NOT NULL DEFAULT 'pending', "
    "comment_refresh_stage INTEGER NOT NULL DEFAULT 0, "
    "last_comments_synced_at DATETIME, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME)",
    "CREATE TABLE feed_item_images ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "feed_item_id INTEGER NOT NULL, "
    "storage_key TEXT NOT NULL, "
    "mime_type TEXT NOT NULL, "
    "size_bytes INTEGER NOT NULL, "
    "width INTEGER, "
    "height INTEGER, "
    "position INTEGER NOT NULL DEFAULT 0, "
    "is_primary BOOLEAN NOT NULL DEFAULT 0, "
    "source_url TEXT, "
    "sha256 TEXT, "
    "caption TEXT, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE source_comments ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "feed_item_id INTEGER NOT NULL, "
    "external_id TEXT NOT NULL, "
    "parent_external_id TEXT, "
    "reply_depth INTEGER NOT NULL DEFAULT 0, "
    "author_label TEXT, "
    "body_text TEXT NOT NULL, "
    "score INTEGER, "
    "selection_bucket VARCHAR(16) NOT NULL DEFAULT 'latest', "
    "published_at DATETIME, "
    "collected_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL)",
    "CREATE TABLE content_clusters ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "title TEXT, "
    "summary TEXT, "
    "deep_summary TEXT, "
    "importance_score REAL, "
    "ai_metadata JSON, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME)",
    "CREATE TABLE cluster_items ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "cluster_id INTEGER NOT NULL, "
    "feed_item_id INTEGER NOT NULL, "
    "is_primary BOOLEAN NOT NULL DEFAULT 0)",
    "CREATE TABLE community_opinion_summaries ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "target_kind VARCHAR(32) NOT NULL, "
    "feed_item_id INTEGER, "
    "cluster_id INTEGER, "
    "summary_text TEXT NOT NULL, "
    "comment_count INTEGER NOT NULL DEFAULT 0, "
    "input_fingerprint VARCHAR(128) NOT NULL, "
    "model_name VARCHAR(128), "
    "generated_at DATETIME, "
    "updated_at DATETIME)",
)


def _make_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        for ddl in _SCHEMA_SQL:
            conn.execute(text(ddl))
    return sessionmaker(bind=engine)


def _seed_item_and_runs(
    factory: sessionmaker[Session],
    *,
    source_type: SourceType = SourceType.HABR,
    external_id: str = "art-1",
    raw_payload: dict[str, Any] | None = None,
) -> tuple[int, int, int]:
    """Создаёт пользователя с completed-запусками, источник и PROCESSED-публикацию."""
    now = datetime.now(UTC)
    with factory() as db:
        user = User(email="user@example.com", password_hash="x", is_guest=False)
        db.add(user)
        db.flush()

        initial_run = UserInitialRun(
            user_id=user.id,
            status="completed",
            generation=1,
            sources_total=1,
            sources_processed=1,
            items_collected=1,
            items_analyzed=1,
            completed_at=now,
        )
        manual_run = UserManualRun(
            user_id=user.id,
            status="completed",
            sources_total=1,
            sources_processed=1,
            items_collected=1,
            items_analyzed=1,
            completed_at=now,
        )
        source = Source(
            type=source_type,
            name="Habr Test",
            canonical_url="https://habr.com/ru/rss/articles/",
            external_id="habr-test",
        )
        db.add_all([initial_run, manual_run, source])
        db.flush()

        item = FeedItem(
            source_id=source.id,
            external_id=external_id,
            title="Быстрая карточка",
            summary="Короткая выжимка новости.",
            body_text="Текст статьи",
            original_url="https://habr.com/ru/articles/1/",
            raw_payload=raw_payload if raw_payload is not None else {"image_urls": ["https://example.com/a.png"]},
            processing_status=ProcessingStatus.PROCESSED,
            published_at=now,
        )
        db.add(item)
        db.commit()
        return item.id, initial_run.id, manual_run.id


def _make_fake_comments(count: int) -> list[RawComment]:
    return [
        RawComment(
            external_id=f"c-{idx}",
            author_label=f"dev_{idx}",
            body_text=f"Содержательный комментарий номер {idx} про производительность.",
            score=10 - idx,
            reply_depth=0,
        )
        for idx in range(1, count + 1)
    ]


@pytest.fixture()
def fake_redis() -> _FakeAsyncRedis:
    client = _FakeAsyncRedis()
    set_async_redis_client_override(client)
    try:
        yield client
    finally:
        set_async_redis_client_override(None)


def test_download_image_bytes_async_offloads_sync_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def _fake_download(
        url: str,
        *,
        max_bytes: int,
        client: Any = None,
        timeout: float = 15.0,
    ) -> bytes:
        captured["url"] = url
        captured["max_bytes"] = max_bytes
        captured["timeout"] = timeout
        return _TINY_PNG

    monkeypatch.setattr("app.services.media.download_image_bytes", _fake_download)

    result = asyncio.run(
        download_image_bytes_async("https://example.com/pic.png", max_bytes=1024, timeout=7.5)
    )
    assert result == _TINY_PNG
    assert captured == {"url": "https://example.com/pic.png", "max_bytes": 1024, "timeout": 7.5}


def test_enrichment_happy_path_media_comments_opinion_and_events(
    fake_redis: _FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_session_factory()
    item_id, initial_run_id, manual_run_id = _seed_item_and_runs(factory)

    def _fake_ingest(
        db: Session,
        *,
        feed_item_id: int,
        candidates: list[RawImageCandidate],
        **_: Any,
    ) -> list[FeedItemImage]:
        assert len(candidates) == 1
        img = FeedItemImage(
            feed_item_id=feed_item_id,
            storage_key="test/img-1.png",
            mime_type="image/png",
            size_bytes=len(_TINY_PNG),
            width=1,
            height=1,
            position=0,
            is_primary=True,
            source_url=candidates[0].source_url,
            sha256="abc123",
        )
        db.add(img)
        db.flush()
        return [img]

    async def _fake_habr_comments(self: Any, ext_id: str) -> list[RawComment]:
        assert ext_id == "art-1"
        return _make_fake_comments(3)

    monkeypatch.setattr(source_sync, "ingest_item_images", _fake_ingest)
    monkeypatch.setattr(source_sync.HabrClient, "get_article_comments", _fake_habr_comments)

    opinion_adapter = _FakeOpinionAdapter()
    opinion_service = CommunityOpinionService(factory, adapter=opinion_adapter, min_comments=3)

    result = asyncio.run(
        run_content_unit_enrichment(
            "feed_item",
            item_id,
            session_factory=factory,
            opinion_service=opinion_service,
        )
    )

    assert result == {
        "kind": "feed_item",
        "unit_id": item_id,
        "media": "completed",
        "opinion": "completed",
        "images_count": 1,
        "comments_saved": 3,
        "has_opinion": True,
    }

    with factory() as db:
        item = db.get(FeedItem, item_id)
        assert item is not None
        assert item.processing_status is ProcessingStatus.PROCESSED
        assert item.last_comments_synced_at is not None

        comments = db.scalars(
            select(SourceComment).where(SourceComment.feed_item_id == item_id)
        ).all()
        assert len(comments) == 3

        opinion = db.scalar(
            select(CommunityOpinionSummary).where(
                CommunityOpinionSummary.target_kind == "feed_item",
                CommunityOpinionSummary.feed_item_id == item_id,
            )
        )
        assert opinion is not None
        assert opinion.summary_text == "Пользователи хвалят скорость."

        assert db.get(UserInitialRun, initial_run_id).status == "completed"  # type: ignore[union-attr]
        assert db.get(UserManualRun, manual_run_id).status == "completed"  # type: ignore[union-attr]

    redis_state = fake_redis.decoded_status(enrichment_status_key("feed_item", item_id))
    assert redis_state["media"] == "completed"
    assert redis_state["opinion"] == "completed"
    assert redis_state["updated_at"].endswith("Z")

    events = fake_redis.events_for(item_events_channel("feed_item", item_id))
    assert len(events) == 2
    assert events[0]["event"] == "item_enriched"
    assert events[0]["data"]["media"] == "completed"
    assert events[0]["data"]["images_count"] == 1
    assert events[0]["data"]["has_opinion"] is False
    assert events[1]["event"] == "item_enriched"
    assert events[1]["data"]["opinion"] == "completed"
    assert events[1]["data"]["has_opinion"] is True
    assert set(events[1]["data"].keys()) == {
        "kind",
        "unit_id",
        "media",
        "opinion",
        "images_count",
        "has_opinion",
        "updated_at",
    }


def test_enrichment_less_than_3_comments_sets_opinion_not_applicable(
    fake_redis: _FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_session_factory()
    item_id, _init_id, _manual_id = _seed_item_and_runs(factory, raw_payload={})

    async def _two_comments(self: Any, ext_id: str) -> list[RawComment]:
        return _make_fake_comments(2)

    monkeypatch.setattr(source_sync.HabrClient, "get_article_comments", _two_comments)

    opinion_adapter = _FakeOpinionAdapter()
    opinion_service = CommunityOpinionService(factory, adapter=opinion_adapter, min_comments=3)

    result = asyncio.run(
        run_content_unit_enrichment(
            "feed_item",
            item_id,
            session_factory=factory,
            opinion_service=opinion_service,
        )
    )

    assert result["media"] == "completed"
    assert result["opinion"] == "not_applicable"
    assert result["has_opinion"] is False
    assert result["comments_saved"] == 2
    assert opinion_adapter.calls == []

    with factory() as db:
        item = db.get(FeedItem, item_id)
        assert item is not None
        assert item.last_comments_synced_at is not None
        assert item.processing_status is ProcessingStatus.PROCESSED

    redis_state = fake_redis.decoded_status(enrichment_status_key("feed_item", item_id))
    assert redis_state["opinion"] == "not_applicable"


def test_enrichment_external_media_and_opinion_failures_isolated(
    fake_redis: _FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    factory = _make_session_factory()
    item_id, initial_run_id, manual_run_id = _seed_item_and_runs(factory)

    def _broken_ingest(*args: Any, **kwargs: Any) -> list[FeedItemImage]:
        raise RuntimeError("S3 недоступен")

    async def _three_comments(self: Any, ext_id: str) -> list[RawComment]:
        return _make_fake_comments(3)

    monkeypatch.setattr(source_sync, "ingest_item_images", _broken_ingest)
    monkeypatch.setattr(source_sync.HabrClient, "get_article_comments", _three_comments)

    opinion_adapter = _FakeOpinionAdapter(error=LLMError("OpenRouter 503"))
    opinion_service = CommunityOpinionService(factory, adapter=opinion_adapter, min_comments=3)

    with caplog.at_level(logging.WARNING):
        result = asyncio.run(
            run_content_unit_enrichment(
                "feed_item",
                item_id,
                session_factory=factory,
                opinion_service=opinion_service,
            )
        )

    assert result["media"] == "failed"
    assert result["opinion"] == "failed"
    assert result["has_opinion"] is False
    assert any("S3 недоступен" in rec.message for rec in caplog.records)
    assert any("OpenRouter 503" in rec.message for rec in caplog.records)

    with factory() as db:
        item = db.get(FeedItem, item_id)
        assert item is not None
        assert item.processing_status is ProcessingStatus.PROCESSED
        assert db.get(UserInitialRun, initial_run_id).status == "completed"  # type: ignore[union-attr]
        assert db.get(UserManualRun, manual_run_id).status == "completed"  # type: ignore[union-attr]

    events = fake_redis.events_for(item_events_channel("feed_item", item_id))
    assert len(events) == 2
    assert events[-1]["data"]["media"] == "failed"
    assert events[-1]["data"]["opinion"] == "failed"


def test_enrichment_cluster_aggregates_members_and_publishes_cluster_channel(
    fake_redis: _FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_session_factory()
    item1_id, _init_id, _manual_id = _seed_item_and_runs(factory, external_id="art-1")

    with factory() as db:
        item1 = db.get(FeedItem, item1_id)
        assert item1 is not None
        item2 = FeedItem(
            source_id=item1.source_id,
            external_id="art-2",
            title="Дубль новости",
            summary="Повтор",
            body_text="Текст",
            original_url="https://habr.com/ru/articles/2/",
            raw_payload={"image_urls": ["https://example.com/b.png"]},
            processing_status=ProcessingStatus.PROCESSED,
        )
        cluster = ContentCluster(title="Кластер", summary="Сводка кластера")
        db.add_all([item2, cluster])
        db.flush()
        db.add_all(
            [
                ClusterItem(cluster_id=cluster.id, feed_item_id=item1_id, is_primary=True),
                ClusterItem(cluster_id=cluster.id, feed_item_id=item2.id, is_primary=False),
            ]
        )
        db.commit()
        cluster_id = cluster.id

    def _fake_ingest(
        db: Session,
        *,
        feed_item_id: int,
        candidates: list[RawImageCandidate],
        **_: Any,
    ) -> list[FeedItemImage]:
        img = FeedItemImage(
            feed_item_id=feed_item_id,
            storage_key=f"test/{feed_item_id}.png",
            mime_type="image/png",
            size_bytes=len(_TINY_PNG),
            width=1,
            height=1,
            position=0,
            is_primary=True,
            source_url=candidates[0].source_url,
            sha256=f"sha-{feed_item_id}",
        )
        db.add(img)
        db.flush()
        return [img]

    async def _comments_by_ext(self: Any, ext_id: str) -> list[RawComment]:
        return _make_fake_comments(2)

    monkeypatch.setattr(source_sync, "ingest_item_images", _fake_ingest)
    monkeypatch.setattr(source_sync.HabrClient, "get_article_comments", _comments_by_ext)

    opinion_adapter = _FakeOpinionAdapter(summary="Общее мнение по кластеру.")
    opinion_service = CommunityOpinionService(factory, adapter=opinion_adapter, min_comments=3)

    result = asyncio.run(
        run_content_unit_enrichment(
            "cluster",
            cluster_id,
            session_factory=factory,
            opinion_service=opinion_service,
        )
    )

    assert result["kind"] == "cluster"
    assert result["unit_id"] == cluster_id
    assert result["media"] == "completed"
    assert result["opinion"] == "completed"
    assert result["images_count"] == 2
    assert result["comments_saved"] == 4
    assert result["has_opinion"] is True

    events = fake_redis.events_for(item_events_channel("cluster", cluster_id))
    assert len(events) == 2
    assert events[-1]["data"]["kind"] == "cluster"
    assert events[-1]["data"]["unit_id"] == cluster_id


def test_enrichment_task_retries_transient_then_marks_failed(
    fake_redis: _FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert enrich_content_unit_task.name == ENRICH_CONTENT_UNIT_TASK_NAME
    assert enrich_content_unit_task.max_retries == 2

    async def _boom(kind: str, unit_id: int) -> dict[str, Any]:
        raise OSError("temporary network reset")

    monkeypatch.setattr(worker_tasks, "run_content_unit_enrichment", _boom)

    retry_calls: list[dict[str, Any]] = []

    def _fake_retry(*, exc: Exception, countdown: int) -> None:
        retry_calls.append({"exc": exc, "countdown": countdown})
        raise RuntimeError("retried")

    fake_self = SimpleNamespace(
        request=SimpleNamespace(retries=0),
        max_retries=2,
        retry=_fake_retry,
    )
    with pytest.raises(RuntimeError, match="retried"):
        enrich_content_unit_task.run.__func__(fake_self, "feed_item", 77)  # type: ignore[attr-defined]
    assert len(retry_calls) == 1
    assert retry_calls[0]["countdown"] == 5

    # Исчерпаны попытки: задача не падает, пишет failed в Redis и публикует item_enriched.
    exhausted_self = SimpleNamespace(
        request=SimpleNamespace(retries=2),
        max_retries=2,
        retry=_fake_retry,
    )
    outcome = enrich_content_unit_task.run.__func__(exhausted_self, "feed_item", 77)  # type: ignore[attr-defined]
    assert outcome["media"] == "failed"
    assert outcome["opinion"] == "failed"
    assert outcome["error"] == "OSError"
    assert fake_redis.decoded_status(enrichment_status_key("feed_item", 77))["media"] == "failed"
    events = fake_redis.events_for(item_events_channel("feed_item", 77))
    assert len(events) == 1
    assert events[0]["data"]["media"] == "failed"
    assert events[0]["data"]["opinion"] == "failed"


def test_default_enrichment_dispatch_sets_pending_before_delay_and_survives_broker_failure(
    fake_redis: _FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delayed: list[tuple[str, int]] = []

    def _fake_delay(kind: str, unit_id: int) -> str:
        fake_redis.timeline.append(f"delay:{kind}:{unit_id}")
        delayed.append((kind, unit_id))
        return "celery-task-1"

    monkeypatch.setattr(worker_tasks.enrich_content_unit_task, "delay", _fake_delay)

    hook = _make_enrichment_dispatch()
    asyncio.run(hook("feed_item", 55))

    key = enrichment_status_key("feed_item", 55)
    assert delayed == [("feed_item", 55)]
    assert fake_redis.decoded_status(key)["media"] == "pending"
    assert fake_redis.decoded_status(key)["opinion"] == "pending"
    assert fake_redis.timeline.index(f"set:{key}:pending:pending") < fake_redis.timeline.index(
        "delay:feed_item:55"
    )

    # При ошибке брокера статус откатывается в idle, исключение пробрасывается в try/except воркера.
    def _broken_delay(kind: str, unit_id: int) -> str:
        raise ConnectionError("broker down")

    monkeypatch.setattr(worker_tasks.enrich_content_unit_task, "delay", _broken_delay)
    with pytest.raises(ConnectionError, match="broker down"):
        asyncio.run(hook("feed_item", 56))
    assert fake_redis.decoded_status(enrichment_status_key("feed_item", 56))["media"] == "idle"
    assert fake_redis.decoded_status(enrichment_status_key("feed_item", 56))["opinion"] == "idle"


def test_enrichment_telegram_opens_connector_downloads_photos_comments_and_closes(
    fake_redis: _FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_session_factory()
    item_id, initial_run_id, manual_run_id = _seed_item_and_runs(
        factory,
        source_type=SourceType.TELEGRAM,
        external_id="album:900",
        raw_payload={"message_id": 102, "message_ids": [101, 102]},
    )
    with factory() as db:
        source = db.scalar(select(Source))
        assert source is not None
        source.canonical_url = "https://t.me/test_channel"
        source.external_id = "-1001234567890"
        db.commit()

    events: list[str] = []

    class _FakeTelegramConnector:
        async def __aenter__(self) -> _FakeTelegramConnector:
            events.append("enter")
            return self

        async def __aexit__(self, *_args: Any) -> None:
            events.append("exit")

        async def resolve_channel(self, source_ref: str) -> SimpleNamespace:
            events.append(f"resolve:{source_ref}")
            return SimpleNamespace(channel_id=1234567890, title="Test Channel", entity=object())

        async def download_post_photos(
            self, _channel: Any, msg_ids: list[int]
        ) -> list[bytes]:
            events.append(f"photos:{msg_ids}")
            return [_TINY_PNG]

        async def fetch_post_comments(self, _channel: Any, msg_id: int) -> list[RawComment]:
            events.append(f"comments:{msg_id}")
            return _make_fake_comments(3)

    def _fake_ingest(
        db: Session,
        *,
        feed_item_id: int,
        candidates: list[RawImageCandidate],
        **_: Any,
    ) -> list[FeedItemImage]:
        assert len(candidates) == 1
        assert candidates[0].raw_bytes == _TINY_PNG
        img = FeedItemImage(
            feed_item_id=feed_item_id,
            storage_key="test/tg-1.png",
            mime_type="image/png",
            size_bytes=len(_TINY_PNG),
            width=1,
            height=1,
            position=0,
            is_primary=True,
            sha256="tg-sha-1",
        )
        db.add(img)
        db.flush()
        return [img]

    monkeypatch.setattr(source_sync, "TelegramConnector", _FakeTelegramConnector)
    monkeypatch.setattr(source_sync, "ingest_item_images", _fake_ingest)

    opinion_adapter = _FakeOpinionAdapter(summary="Мнение из комментариев Telegram.")
    opinion_service = CommunityOpinionService(factory, adapter=opinion_adapter, min_comments=3)

    result = asyncio.run(
        run_content_unit_enrichment(
            "feed_item",
            item_id,
            session_factory=factory,
            opinion_service=opinion_service,
        )
    )

    assert events == [
        "enter",
        "resolve:https://t.me/test_channel",
        "photos:[101, 102]",
        "comments:102",
        "exit",
    ]
    assert result["media"] == "completed"
    assert result["opinion"] == "completed"
    assert result["images_count"] == 1
    assert result["comments_saved"] == 3
    assert result["has_opinion"] is True

    with factory() as db:
        item = db.get(FeedItem, item_id)
        assert item is not None
        assert item.processing_status is ProcessingStatus.PROCESSED
        assert item.last_comments_synced_at is not None
        assert db.get(UserInitialRun, initial_run_id).status == "completed"  # type: ignore[union-attr]
        assert db.get(UserManualRun, manual_run_id).status == "completed"  # type: ignore[union-attr]


def test_enrichment_telegram_unconfigured_or_error_never_fakes_sync_timestamp(
    fake_redis: _FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.connectors.telegram.errors import TelegramConfigurationError

    factory = _make_session_factory()
    item_id, initial_run_id, manual_run_id = _seed_item_and_runs(
        factory,
        source_type=SourceType.TELEGRAM,
        external_id="message:77",
        raw_payload={"message_id": 77, "message_ids": [77]},
    )
    with factory() as db:
        source = db.scalar(select(Source))
        assert source is not None
        source.canonical_url = "https://t.me/private_channel"
        db.commit()

    # 1. Telegram не настроен -> честный failed, last_comments_synced_at остаётся None.
    class _UnconfiguredTelegramConnector:
        async def __aenter__(self) -> _UnconfiguredTelegramConnector:
            raise TelegramConfigurationError("TELEGRAM_SESSION не задан")

        async def __aexit__(self, *_args: Any) -> None:
            return None

    monkeypatch.setattr(source_sync, "TelegramConnector", _UnconfiguredTelegramConnector)
    opinion_service = CommunityOpinionService(
        factory, adapter=_FakeOpinionAdapter(), min_comments=3
    )

    res_unconf = asyncio.run(
        run_content_unit_enrichment(
            "feed_item",
            item_id,
            session_factory=factory,
            opinion_service=opinion_service,
        )
    )
    assert res_unconf["media"] == "failed"
    assert res_unconf["opinion"] == "failed"
    with factory() as db:
        item = db.get(FeedItem, item_id)
        assert item is not None
        assert item.last_comments_synced_at is None
        assert item.processing_status is ProcessingStatus.PROCESSED
        assert db.get(UserInitialRun, initial_run_id).status == "completed"  # type: ignore[union-attr]
        assert db.get(UserManualRun, manual_run_id).status == "completed"  # type: ignore[union-attr]

    # 2. Ошибка resolve_channel -> коннектор всё равно закрыт, last_comments_synced_at None.
    closed_flag: list[bool] = []

    class _FailingResolveConnector:
        async def __aenter__(self) -> _FailingResolveConnector:
            return self

        async def __aexit__(self, *_args: Any) -> None:
            closed_flag.append(True)

        async def resolve_channel(self, _source_ref: str) -> Any:
            raise RuntimeError("channel unavailable")

    monkeypatch.setattr(source_sync, "TelegramConnector", _FailingResolveConnector)
    res_fail = asyncio.run(
        run_content_unit_enrichment(
            "feed_item",
            item_id,
            session_factory=factory,
            opinion_service=opinion_service,
        )
    )
    assert closed_flag == [True]
    assert res_fail["media"] == "failed"
    assert res_fail["opinion"] == "failed"
    with factory() as db:
        item = db.get(FeedItem, item_id)
        assert item is not None
        assert item.last_comments_synced_at is None
        assert item.processing_status is ProcessingStatus.PROCESSED


@pytest.mark.parametrize(
    "raw_payload",
    [
        {"message_ids": ["abc"]},
        {"message_ids": [None]},
        {"message_ids": [True]},
        {"message_ids": [{"id": 1}]},
        {"message_ids": [101, "abc"]},
        {"message_id": True},
    ],
)
def test_enrichment_telegram_malformed_message_ids_degrades_gracefully(
    raw_payload: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """LOW #2: некорректные message_ids в raw_payload не роняют обогащение ValueError."""
    factory = _make_session_factory()
    item_id, _initial_run_id, _manual_run_id = _seed_item_and_runs(
        factory,
        source_type=SourceType.TELEGRAM,
        external_id="message:bad",
        raw_payload=raw_payload,
    )

    with caplog.at_level(logging.WARNING, logger="app.services.source_sync"):
        result = asyncio.run(
            source_sync.enrich_feed_item_media_and_comments(factory, item_id)
        )

    assert result.media_ok is False
    assert result.comments_ok is False
    assert any(record.levelno == logging.WARNING for record in caplog.records)
    with factory() as db:
        item = db.get(FeedItem, item_id)
        assert item is not None
        assert item.last_comments_synced_at is None
