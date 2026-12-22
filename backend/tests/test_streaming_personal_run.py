"""Интеграционные и негативные тесты потокового персонального конвейера (010, US1)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.base import LLMError
from app.ai.dto import (
    ImportanceInput,
    ImportanceResult,
    RelevanceInput,
    RelevanceResult,
    SummaryResult,
)
from app.ai.importance import IMPORTANCE_AGGREGATION_VERSION, IMPORTANCE_WEIGHTS
from app.core.config import Settings
from app.core.redis import (
    set_async_redis_client_override,
    user_events_channel,
)
from app.models.enums import ProcessingStatus, SourceType
from app.models.feed_item import FeedItem
from app.models.source import Source
from app.models.user_initial_run import UserInitialRun
from app.models.user_item_score import UserItemScore
from app.models.user_manual_run import UserManualRun
from app.pipeline.analysis import analyze_single_unit_streaming
from app.pipeline.lock import PipelineLockBusy
from app.pipeline.onboarding_run import _OnboardingRunStateAdapter
from app.pipeline.personal_run import run_personal_pipeline
from app.pipeline.run import normalize_and_cluster_source_batch
from app.services import source_sync
from app.services.source_sync import SourceSyncResult
from tests.fake_run_lock import FakeRunLock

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
    "CREATE TABLE user_sources ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, "
    "source_id INTEGER NOT NULL, "
    "enabled BOOLEAN NOT NULL DEFAULT 1, "
    "display_name TEXT, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE user_interests ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, "
    "text TEXT NOT NULL, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP)",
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
    "queued_at DATETIME NOT NULL, "
    "started_at DATETIME, "
    "completed_at DATETIME, "
    "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE feed_items ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "source_id INTEGER NOT NULL, "
    "external_id TEXT NOT NULL, "
    "title TEXT, "
    "body_text TEXT NOT NULL, "
    "original_url TEXT NOT NULL, "
    "author TEXT, "
    "published_at DATETIME, "
    "collected_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "raw_payload TEXT, "
    "extracted_entities TEXT, "
    "content_hash TEXT, "
    "summary TEXT, "
    "importance_score REAL, "
    "ai_metadata TEXT, "
    "processing_status TEXT NOT NULL DEFAULT 'pending', "
    "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME, "
    "comment_refresh_stage INTEGER NOT NULL DEFAULT 0, "
    "last_comments_synced_at DATETIME)",
    "CREATE TABLE content_clusters ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "title TEXT, "
    "summary TEXT, "
    "importance_score REAL, "
    "ai_metadata TEXT, "
    "created_at DATETIME)",
    "CREATE TABLE cluster_items ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "cluster_id INTEGER NOT NULL, "
    "feed_item_id INTEGER NOT NULL, "
    "is_primary BOOLEAN NOT NULL)",
    "CREATE TABLE user_item_scores ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, "
    "feed_item_id INTEGER, "
    "cluster_id INTEGER, "
    "relevance_score REAL, "
    "rank_score REAL, "
    "reason TEXT, "
    "calculated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "analysis_metadata TEXT)",
)


def _digest(seed: str) -> str:
    return f"v1:{hashlib.sha256(seed.encode()).hexdigest()}"


def _make_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        for ddl in _SCHEMA_SQL:
            conn.execute(text(ddl))
    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed_user(
    factory: sessionmaker[Session],
    *,
    source_ids: list[int],
    interests: list[str] | None = None,
    generation: int = 1,
) -> int:
    with factory() as session:
        session.execute(
            text("INSERT INTO users (email, password_hash) VALUES ('stream@test.local', 'hash')")
        )
        user_id = int(
            session.scalar(text("SELECT id FROM users WHERE email = 'stream@test.local'"))
        )
        for sid in source_ids:
            if session.get(Source, sid) is None:
                session.add(
                    Source(
                        id=sid,
                        type=SourceType.TELEGRAM,
                        name=f"src-{sid}",
                        canonical_url=f"https://t.me/src_{sid}",
                    )
                )
            session.execute(
                text(
                    "INSERT INTO user_sources (user_id, source_id, enabled) VALUES (:uid, :sid, 1)"
                ),
                {"uid": user_id, "sid": sid},
            )
        for interest in interests or []:
            session.execute(
                text("INSERT INTO user_interests (user_id, text) VALUES (:uid, :t)"),
                {"uid": user_id, "t": interest},
            )
        now = datetime.now(UTC).replace(tzinfo=None)
        session.add(
            UserInitialRun(
                user_id=user_id,
                status="queued",
                generation=generation,
                sources_total=len(source_ids),
                queued_at=now,
                updated_at=now,
            )
        )
        session.commit()
        return user_id


def _seed_pending_item(
    factory: sessionmaker[Session],
    *,
    source_id: int,
    external_id: str,
    title: str,
    body: str,
) -> int:
    with factory() as session:
        item = FeedItem(
            source_id=source_id,
            external_id=external_id,
            title=title,
            body_text=body,
            original_url=f"https://example.com/{external_id}",
            raw_payload={
                "title": title,
                "body": body,
                "url": f"https://example.com/{external_id}",
            },
            processing_status=ProcessingStatus.PENDING,
        )
        session.add(item)
        session.commit()
        return item.id


class _FakeRedis:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel: str, message: str) -> int:
        if self.fail:
            raise ConnectionError("redis down")
        self.published.append((channel, message))
        return 1


class _FakeSummarizer:
    def __init__(self, *, on_call: Any = None, fail_ids: set[int] | None = None) -> None:
        self.calls: list[int] = []
        self.on_call = on_call
        self.fail_ids = fail_ids or set()

    def validate_configuration(self) -> None:
        return None

    def requires_provider_call(
        self, unit: Any, *, prior_result: Any = None, force: bool = False
    ) -> bool:
        body = "|".join(sorted(item.body_text for item in unit.feed_items))
        fp = _digest(f"{unit.kind}:{unit.id}:{body}")
        return prior_result is None or prior_result.fingerprint != fp

    async def summarize(self, unit: Any, *, prior_result: Any = None, force: bool = False) -> Any:
        body = "|".join(sorted(item.body_text for item in unit.feed_items))
        fp = _digest(f"{unit.kind}:{unit.id}:{body}")
        self.calls.append(unit.id)
        if self.on_call is not None:
            await self.on_call(unit.id)
        if unit.id in self.fail_ids:
            raise LLMError("summary boom")
        return SimpleNamespace(
            result=SummaryResult(
                title=f"AI title {unit.id}",
                summary=f"Lead summary {unit.id}.",
                deep_summary=f"Deep breakdown {unit.id}.",
                fingerprint=fp,
                provider="test",
                preset="test",
            ),
            reused=False,
        )


class _FakeImportance:
    def __init__(self, *, delay: float = 0.0, events: list[str] | None = None) -> None:
        self.delay = delay
        self.events = events
        self.calls: list[str] = []

    def validate_configuration(self) -> None:
        return None

    def requires_provider_call(
        self, data: Any, *, prior_result: Any = None, force: bool = False
    ) -> bool:
        summary = data.summary if isinstance(data, ImportanceInput) else data["summary"]
        fp = _digest(f"imp:{summary}")
        return prior_result is None or prior_result.fingerprint != fp

    async def score_importance(
        self, data: Any, *, prior_result: Any = None, force: bool = False
    ) -> Any:
        summary = data.summary if isinstance(data, ImportanceInput) else data["summary"]
        self.calls.append(summary)
        if self.events is not None:
            self.events.append("importance_start")
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        if self.events is not None:
            self.events.append("importance_end")
        return SimpleNamespace(
            result=ImportanceResult(
                scale_score=2.0,
                significance_score=1.5,
                reaction_score=0.5,
                total_score=4.0,
                weights=IMPORTANCE_WEIGHTS,
                aggregation_version=IMPORTANCE_AGGREGATION_VERSION,
                fingerprint=_digest(f"imp:{summary}"),
                provider="test",
                model="test",
            ),
            reused=False,
        )


class _FakeDirectRelevance:
    def __init__(
        self,
        *,
        delay: float = 0.0,
        fail: bool = False,
        events: list[str] | None = None,
    ) -> None:
        self.delay = delay
        self.fail = fail
        self.events = events
        self.calls: list[str] = []

    def validate_configuration(self) -> None:
        return None

    async def score_relevance(
        self, value: Any, *, prior_result: Any = None, force: bool = False
    ) -> Any:
        inp = value if isinstance(value, RelevanceInput) else RelevanceInput.model_validate(value)
        self.calls.append(inp.summary)
        if self.events is not None:
            self.events.append("relevance_start")
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise LLMError("relevance boom")
        if self.events is not None:
            self.events.append("relevance_end")
        return SimpleNamespace(
            result=RelevanceResult(
                relevance=0.87,
                fingerprint=_digest(f"rel:{inp.summary}:{'|'.join(inp.interests)}"),
                provider="test",
                model="test",
            ),
            reused=False,
        )


class _SlowOpinionMustNotRun:
    def __init__(self) -> None:
        self.calls = 0

    async def refresh_for_feed_item(self, _item_id: int) -> str:
        self.calls += 1
        await asyncio.sleep(5)
        return "created"

    async def refresh_for_cluster(self, _cluster_id: int) -> str:
        self.calls += 1
        await asyncio.sleep(5)
        return "created"


def test_sync_source_text_only_skips_media_and_offloads_sync_connectors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_yt = SimpleNamespace(
        id=1,
        type=SourceType.YOUTUBE,
        canonical_url="https://youtube.test/@fast",
        external_id="yt1",
    )
    source_rd = SimpleNamespace(
        id=2,
        type=SourceType.REDDIT,
        canonical_url="https://reddit.test/r/python",
        external_id="python",
    )
    sources = {1: source_yt, 2: source_rd}
    media_calls: list[int] = []

    class _Session:
        def __enter__(self) -> _Session:
            return self

        def __exit__(self, *_args: Any) -> bool:
            return False

        def get(self, _model: Any, sid: int) -> Any:
            return sources.get(sid)

        def commit(self) -> None:
            return None

    class _FakeYT:
        def fetch(self, _url: str, *, limit: int, session_factory: Any) -> Any:
            time.sleep(0.08)
            return SimpleNamespace(items=[object()])

    def _fake_reddit(_factory: Any, _sub: str, *, limit: int | None) -> Any:
        time.sleep(0.08)
        return SimpleNamespace(fetched=1, saved=1)

    async def _fake_media(*_args: Any, **kwargs: Any) -> None:
        media_calls.append(kwargs["source_id"])

    monkeypatch.setattr(source_sync, "YouTubeConnector", _FakeYT)
    monkeypatch.setattr(
        source_sync,
        "persist_fetch",
        lambda _s, _f, *, source: SimpleNamespace(inserted=1, updated=0),
    )
    monkeypatch.setattr(source_sync, "sync_reddit", _fake_reddit)
    monkeypatch.setattr(source_sync, "_collect_media_and_comments_for_source", _fake_media)

    async def _run() -> list[SourceSyncResult]:
        heartbeat_ticks = 0
        stop = asyncio.Event()

        async def _watchdog_probe() -> None:
            nonlocal heartbeat_ticks
            while not stop.is_set():
                heartbeat_ticks += 1
                await asyncio.sleep(0.015)

        probe = asyncio.create_task(_watchdog_probe())
        results = [
            res
            async for res in source_sync.sync_sources_parallel_text_only(
                [1, 2], session_factory=_Session, limit=5  # type: ignore[arg-type]
            )
        ]
        stop.set()
        await probe
        assert heartbeat_ticks >= 3
        return results

    results = asyncio.run(_run())
    assert {r.source_id for r in results} == {1, 2}
    assert all(r.status == "collected" for r in results)
    assert media_calls == []


def test_normalize_batch_transitions_quota_selected_to_processing_and_leaves_overflow_pending(
) -> None:
    factory = _make_factory()
    _seed_user(factory, source_ids=[10, 20])
    i1 = _seed_pending_item(factory, source_id=10, external_id="a1", title="A1", body="Body A1")
    i2 = _seed_pending_item(factory, source_id=10, external_id="a2", title="A2", body="Body A2")
    foreign = _seed_pending_item(
        factory, source_id=20, external_id="b1", title="B1", body="Body B1"
    )

    batch = normalize_and_cluster_source_batch(
        factory,
        source_id=10,
        limit=5,
        claim_quota=lambda _count: 1,
    )

    assert len(batch.units) == 1
    selected_id = batch.units[0][1]
    overflow_id = i1 if selected_id == i2 else i2
    assert batch.overflow_item_ids == (overflow_id,)

    with factory() as session:
        assert session.get(FeedItem, selected_id).processing_status is ProcessingStatus.PROCESSING  # type: ignore[union-attr]
        assert session.get(FeedItem, overflow_id).processing_status is ProcessingStatus.PENDING  # type: ignore[union-attr]
        assert session.get(FeedItem, foreign).processing_status is ProcessingStatus.PENDING  # type: ignore[union-attr]


def test_streaming_parallel_fetch_fast_card_before_slow_source_and_detached_opinion(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[1, 2], interests=["python"])
    fast_item_id = _seed_pending_item(
        factory,
        source_id=1,
        external_id="fast-1",
        title="Fast raw",
        body="Fast Python news body",
    )
    slow_item_id = _seed_pending_item(
        factory,
        source_id=2,
        external_id="slow-1",
        title="Slow raw",
        body="Slow source news body",
    )
    fake_redis = _FakeRedis()
    set_async_redis_client_override(fake_redis)

    events: list[str] = []
    status_mid_ai: list[ProcessingStatus] = []
    ready_hooks: list[tuple[str, int]] = []
    release_slow_source = asyncio.Event()

    async def _fake_parallel_sync(
        source_ids: Any, *, session_factory: Any = None, limit: int | None = None
    ):
        assert list(sorted(source_ids)) == [1, 2]
        events.append("fast_source_done")
        yield SourceSyncResult(1, "telegram", "collected", fetched=1, saved=1)
        await release_slow_source.wait()
        events.append("slow_source_failed")
        yield SourceSyncResult(2, "telegram", "failed", reason="timeout")

    async def _on_summarize(unit_id: int) -> None:
        if unit_id == fast_item_id:
            with factory() as session:
                row = session.get(FeedItem, fast_item_id)
                assert row is not None
                status_mid_ai.append(row.processing_status)
            # Пока медленный источник ещё не завершился, быстрая карточка уже в AI!
            events.append("fast_card_ai")
            release_slow_source.set()

    monkeypatch.setattr(
        "app.pipeline.personal_run.sync_sources_parallel_text_only",
        _fake_parallel_sync,
    )
    opinion = _SlowOpinionMustNotRun()
    caplog.set_level(logging.INFO, logger="app.pipeline.personal_run")

    try:
        result = asyncio.run(
            run_personal_pipeline(
                user_id,
                adapter=_OnboardingRunStateAdapter(user_id, 1),
                source_limit=5,
                ai_limit=15,
                enrichment_concurrency=4,
                empty_sources_status="skipped",
                stale_status="stale_generation",
                session_factory=factory,
                lock=FakeRunLock(),
                summarization_service=_FakeSummarizer(on_call=_on_summarize),  # type: ignore[arg-type]
                importance_service=_FakeImportance(delay=0.05, events=events),  # type: ignore[arg-type]
                direct_relevance_service=_FakeDirectRelevance(delay=0.05, events=events),  # type: ignore[arg-type]
                opinion_service=opinion,  # type: ignore[arg-type]
                dispatch=lambda _k, _u: None,
                on_unit_ready=lambda k, uid: ready_hooks.append((k, uid)),
            )
        )
    finally:
        set_async_redis_client_override(None)

    assert status_mid_ai == [ProcessingStatus.PROCESSING]
    assert events.index("fast_card_ai") < events.index("slow_source_failed")
    # importance и personal_relevance запускаются параллельно, а не последовательно.
    assert events.index("relevance_start") < events.index("importance_end")
    assert opinion.calls == 0
    assert ready_hooks == [("feed_item", fast_item_id)]

    assert result.status == "completed_with_warnings"
    assert result.reason_code == "partial_source_failure"
    assert result.items_analyzed == 1
    assert result.scores_updated == 1

    with factory() as session:
        fast_row = session.get(FeedItem, fast_item_id)
        slow_row = session.get(FeedItem, slow_item_id)
        score = session.scalar(
            select(UserItemScore).where(
                UserItemScore.user_id == user_id,
                UserItemScore.feed_item_id == fast_item_id,
            )
        )
        assert fast_row is not None and fast_row.processing_status is ProcessingStatus.PROCESSED
        assert slow_row is not None and slow_row.processing_status is ProcessingStatus.PENDING
        assert score is not None and score.relevance_score == pytest.approx(0.87)

    user_channel = user_events_channel(user_id)
    assert any(ch == user_channel and '"card_ready"' in msg for ch, msg in fake_redis.published)
    assert any(ch == user_channel and '"run_status"' in msg for ch, msg in fake_redis.published)
    assert any("first_card_ready_ms=" in rec.message for rec in caplog.records)


def test_relevance_timeout_degrades_gracefully_and_still_publishes_card() -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[1], interests=["rust"])
    item_id = _seed_pending_item(
        factory, source_id=1, external_id="rel-to", title="Raw", body="Rust async runtime"
    )
    with factory() as session:
        row = session.get(FeedItem, item_id)
        assert row is not None
        row.processing_status = ProcessingStatus.PROCESSING
        session.commit()

    res = asyncio.run(
        analyze_single_unit_streaming(
            session_factory=factory,
            kind="feed_item",
            unit_id=item_id,
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            user_id=user_id,
            user_interests=["rust"],
            relevance_service=_FakeDirectRelevance(delay=0.25),  # type: ignore[arg-type]
            relevance_timeout_seconds=0.05,
        )
    )

    assert res.status == "succeeded"
    assert res.relevance_status == "timeout"
    assert res.relevance_failed is True
    with factory() as session:
        row = session.get(FeedItem, item_id)
        assert row is not None
        assert row.processing_status is ProcessingStatus.PROCESSED
        assert row.summary == f"Lead summary {item_id}."
        assert row.importance_score == pytest.approx(4.0)


def test_redis_publish_failure_does_not_crash_streaming_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[1], interests=[])
    _seed_pending_item(factory, source_id=1, external_id="r1", title="T1", body="Body 1")
    set_async_redis_client_override(_FakeRedis(fail=True))

    async def _fake_sync(*_args: Any, **_kwargs: Any):
        yield SourceSyncResult(1, "telegram", "collected", fetched=1, saved=1)

    monkeypatch.setattr(
        "app.pipeline.personal_run.sync_sources_parallel_text_only",
        _fake_sync,
    )
    try:
        result = asyncio.run(
            run_personal_pipeline(
                user_id,
                adapter=_OnboardingRunStateAdapter(user_id, 1),
                source_limit=5,
                ai_limit=15,
                enrichment_concurrency=2,
                session_factory=factory,
                lock=FakeRunLock(),
                summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
                importance_service=_FakeImportance(),  # type: ignore[arg-type]
                dispatch=lambda _k, _u: None,
                on_unit_ready=lambda _k, _u: None,
            )
        )
    finally:
        set_async_redis_client_override(None)

    assert result.status == "completed"
    assert result.items_analyzed == 1


def test_lock_contention_and_stale_generation_stop_event_publishing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[1], generation=1)
    _seed_pending_item(factory, source_id=1, external_id="g1", title="T", body="Body")
    fake_redis = _FakeRedis()
    set_async_redis_client_override(fake_redis)

    class _BusyLock(FakeRunLock):
        def acquire(self) -> bool:
            return False

    try:
        with pytest.raises(PipelineLockBusy):
            asyncio.run(
                run_personal_pipeline(
                    user_id,
                    adapter=_OnboardingRunStateAdapter(user_id, 1),
                    source_limit=5,
                    ai_limit=15,
                    enrichment_concurrency=2,
                    session_factory=factory,
                    lock=_BusyLock(),
                )
            )
        assert fake_redis.published == []

        async def _bump_and_yield(*_args: Any, **_kwargs: Any):
            with factory() as session:
                run = session.scalar(
                    select(UserInitialRun).where(UserInitialRun.user_id == user_id)
                )
                assert run is not None
                run.generation = 2
                run.status = "queued"
                session.commit()
            yield SourceSyncResult(1, "telegram", "collected", fetched=1, saved=1)

        monkeypatch.setattr(
            "app.pipeline.personal_run.sync_sources_parallel_text_only",
            _bump_and_yield,
        )
        res = asyncio.run(
            run_personal_pipeline(
                user_id,
                adapter=_OnboardingRunStateAdapter(user_id, 1),
                source_limit=5,
                ai_limit=15,
                enrichment_concurrency=2,
                stale_status="stale_generation",
                session_factory=factory,
                lock=FakeRunLock(),
                summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
                importance_service=_FakeImportance(),  # type: ignore[arg-type]
                dispatch=lambda _k, _u: None,
                on_unit_ready=lambda _k, _u: None,
            )
        )
    finally:
        set_async_redis_client_override(None)

    assert res.status == "stale_generation"
    assert fake_redis.published == []
    with factory() as session:
        run = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == user_id))
        assert run is not None and run.generation == 2 and run.status == "queued"
        assert session.scalar(select(UserManualRun)) is None
    assert Settings().personal_relevance_timeout_seconds == 10.0


def test_two_sources_inflight_cluster_survives_and_late_duplicate_attaches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CRITICAL #2: кластер в PROCESSING не удаляется источником #2, поздний дубль прикрепляется."""
    from app.models.content_cluster import ClusterItem, ContentCluster

    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[1, 2], interests=[])
    i1 = _seed_pending_item(
        factory,
        source_id=1,
        external_id="dup-1",
        title="Релиз uPIVO 2.0",
        body="Вышла новая быстрая версия потокового конвейера uPIVO.",
    )
    i2 = _seed_pending_item(
        factory,
        source_id=1,
        external_id="dup-2",
        title="Релиз uPIVO 2.0",
        body="Вышла новая быстрая версия потокового конвейера uPIVO.",
    )
    i_late = _seed_pending_item(
        factory,
        source_id=2,
        external_id="dup-3",
        title="Релиз uPIVO 2.0",
        body="Вышла новая быстрая версия потокового конвейера uPIVO.",
    )

    source2_finished = asyncio.Event()
    source1_in_ai = asyncio.Event()
    mid_race_cluster_ids: list[int] = []
    mid_race_late_statuses: list[ProcessingStatus] = []

    async def _fake_parallel_sync(
        _source_ids: Any, *, session_factory: Any = None, limit: int | None = None
    ):
        yield SourceSyncResult(1, "telegram", "collected", fetched=2, saved=2)
        await source1_in_ai.wait()
        yield SourceSyncResult(2, "telegram", "collected", fetched=1, saved=1)
        # Даём циклу обработать batch источника #2 до отпускания воркера #1.
        await asyncio.sleep(0.05)
        with factory() as session:
            mid_race_cluster_ids.extend(session.scalars(select(ContentCluster.id)).all())
            late_row = session.get(FeedItem, i_late)
            assert late_row is not None
            mid_race_late_statuses.append(late_row.processing_status)
        source2_finished.set()

    summarizer = _FakeSummarizer(
        on_call=lambda _unit_id: _hold_until_source2(source1_in_ai, source2_finished)
    )

    async def _hold_until_source2(started: asyncio.Event, gate: asyncio.Event) -> None:
        started.set()
        await gate.wait()

    fake_redis = _FakeRedis()
    set_async_redis_client_override(fake_redis)
    monkeypatch.setattr(
        "app.pipeline.personal_run.sync_sources_parallel_text_only",
        _fake_parallel_sync,
    )
    try:
        result = asyncio.run(
            run_personal_pipeline(
                user_id,
                adapter=_OnboardingRunStateAdapter(user_id, 1),
                source_limit=5,
                ai_limit=15,
                enrichment_concurrency=2,
                session_factory=factory,
                lock=FakeRunLock(),
                summarization_service=summarizer,  # type: ignore[arg-type]
                importance_service=_FakeImportance(),  # type: ignore[arg-type]
                dispatch=lambda _k, _u: None,
                on_unit_ready=lambda _k, _u: None,
            )
        )
    finally:
        set_async_redis_client_override(None)

    assert len(mid_race_cluster_ids) == 1
    assert mid_race_late_statuses == [ProcessingStatus.PENDING]
    assert result.status == "completed"
    assert result.items_analyzed == 1

    with factory() as session:
        clusters = session.scalars(select(ContentCluster)).all()
        assert len(clusters) == 1
        cluster = clusters[0]
        assert cluster.summary is not None
        links = session.scalars(
            select(ClusterItem)
            .where(ClusterItem.cluster_id == cluster.id)
            .order_by(ClusterItem.feed_item_id)
        ).all()
        assert [link.feed_item_id for link in links] == sorted([i1, i2, i_late])
        late_link = next(link for link in links if link.feed_item_id == i_late)
        assert late_link.is_primary is False
        for fid in (i1, i2, i_late):
            row = session.get(FeedItem, fid)
            assert row is not None and row.processing_status is ProcessingStatus.PROCESSED


def test_stale_candidate_and_cancellation_revert_processing_without_clobbering_processed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """На stale_candidate и CancelledError PROCESSING -> PENDING, PROCESSED не трогается."""
    from app.ai.repository import ContentUnitAnalysisRepository, SaveDisposition

    factory = _make_factory()
    _seed_user(factory, source_ids=[1], interests=[])
    stale_item_id = _seed_pending_item(
        factory, source_id=1, external_id="stale-1", title="S", body="Stale body"
    )
    cancel_item_id = _seed_pending_item(
        factory, source_id=1, external_id="cancel-1", title="C", body="Cancel body"
    )
    processed_item_id = _seed_pending_item(
        factory, source_id=1, external_id="done-1", title="D", body="Done body"
    )
    with factory() as session:
        session.get(FeedItem, stale_item_id).processing_status = ProcessingStatus.PROCESSING  # type: ignore[union-attr]
        session.get(FeedItem, cancel_item_id).processing_status = ProcessingStatus.PROCESSING  # type: ignore[union-attr]
        session.get(FeedItem, processed_item_id).processing_status = ProcessingStatus.PROCESSED  # type: ignore[union-attr]
        session.commit()

    monkeypatch.setattr(
        ContentUnitAnalysisRepository,
        "save_summary",
        lambda self, *args, **kwargs: SaveDisposition.STALE_CANDIDATE,
    )
    res_stale = asyncio.run(
        analyze_single_unit_streaming(
            session_factory=factory,
            kind="feed_item",
            unit_id=stale_item_id,
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
        )
    )
    assert res_stale.status == "stale_candidate"

    async def _raise_cancel(_unit_id: int) -> None:
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            analyze_single_unit_streaming(
                session_factory=factory,
                kind="feed_item",
                unit_id=cancel_item_id,
                summarization_service=_FakeSummarizer(on_call=_raise_cancel),  # type: ignore[arg-type]
                importance_service=_FakeImportance(),  # type: ignore[arg-type]
            )
        )

    with factory() as session:
        stale_row = session.get(FeedItem, stale_item_id)
        cancel_row = session.get(FeedItem, cancel_item_id)
        done_row = session.get(FeedItem, processed_item_id)
        assert stale_row is not None and stale_row.processing_status is ProcessingStatus.PENDING
        assert cancel_row is not None and cancel_row.processing_status is ProcessingStatus.PENDING
        assert done_row is not None and done_row.processing_status is ProcessingStatus.PROCESSED


def test_reused_already_enriched_unit_skips_enrichment_hook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MEDIUM #1: переиспользованная уже обогащённая карточка не дёргает unit_ready_hook."""
    from app.ai.analysis_metadata import summary_lineage_fingerprint
    from app.ai.repository import ContentUnitAnalysisRepository, SaveDisposition
    from app.pipeline.run import _extract_entities

    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[1], interests=[])
    enriched_id = _seed_pending_item(
        factory, source_id=1, external_id="enr-1", title="Готовая", body="Уже обогащённый текст"
    )
    unenriched_id = _seed_pending_item(
        factory, source_id=1, external_id="enr-2", title="Необогащённая", body="Без комментариев"
    )

    repo = ContentUnitAnalysisRepository()
    with factory() as session:
        for fid, synced_at in ((enriched_id, datetime.now(UTC)), (unenriched_id, None)):
            row = session.get(FeedItem, fid)
            assert row is not None
            row.processing_status = ProcessingStatus.NORMALIZED
            row.last_comments_synced_at = synced_at
            session.flush()
        _extract_entities(session, source_ids=(1,))
        for fid in (enriched_id, unenriched_id):
            row = session.get(FeedItem, fid)
            assert row is not None
            snap = repo.load_snapshot(session, kind="feed_item", unit_id=fid)
            assert snap is not None
            summary = SummaryResult(
                title=f"AI title {fid}",
                summary=f"Lead summary {fid}.",
                deep_summary=f"Deep breakdown {fid}.",
                fingerprint=_digest(f"feed_item:{fid}:{row.body_text}"),
                provider="test",
                preset="test",
            )
            importance = ImportanceResult(
                scale_score=2.0,
                significance_score=1.5,
                reaction_score=0.5,
                total_score=4.0,
                weights=IMPORTANCE_WEIGHTS,
                aggregation_version=IMPORTANCE_AGGREGATION_VERSION,
                fingerprint=_digest(f"imp:{summary.summary}"),
                provider="test",
                model="test",
            )
            assert (
                repo.save_summary(
                    session,
                    kind="feed_item",
                    unit_id=fid,
                    expected_input_fingerprint=snap.input_fingerprint,
                    result=summary,
                )
                is SaveDisposition.CURRENT
            )
            assert (
                repo.save_importance(
                    session,
                    kind="feed_item",
                    unit_id=fid,
                    expected_input_fingerprint=snap.input_fingerprint,
                    expected_summary_lineage_fingerprint=summary_lineage_fingerprint(summary),
                    result=importance,
                )
                is SaveDisposition.CURRENT
            )
            assert repo.mark_unit_processed(
                session,
                kind="feed_item",
                unit_id=fid,
                expected_input_fingerprint=snap.input_fingerprint,
                expected_summary=summary,
                expected_importance=importance,
            )
        session.commit()

    async def _fake_sync(*_args: Any, **_kwargs: Any):
        yield SourceSyncResult(1, "telegram", "collected", fetched=2, saved=2)

    ready_hooks: list[tuple[str, int]] = []
    set_async_redis_client_override(_FakeRedis())
    monkeypatch.setattr(
        "app.pipeline.personal_run.sync_sources_parallel_text_only",
        _fake_sync,
    )
    try:
        result = asyncio.run(
            run_personal_pipeline(
                user_id,
                adapter=_OnboardingRunStateAdapter(user_id, 1),
                source_limit=5,
                ai_limit=15,
                enrichment_concurrency=2,
                session_factory=factory,
                lock=FakeRunLock(),
                summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
                importance_service=_FakeImportance(),  # type: ignore[arg-type]
                dispatch=lambda _k, _u: None,
                on_unit_ready=lambda k, uid: ready_hooks.append((k, uid)),
            )
        )
    finally:
        set_async_redis_client_override(None)

    assert result.items_reused == 2
    assert ready_hooks == [("feed_item", unenriched_id)]


def test_reconcile_deferred_duplicates_dissolves_unsummarized_pair_cluster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LOW #1: склеившиеся при докреплении дубли не остаются в сыром кластере."""
    from app.models.content_cluster import ClusterItem, ContentCluster
    from app.pipeline.personal_run import _reconcile_deferred_duplicates

    factory = _make_factory()
    _seed_user(factory, source_ids=[1, 2], interests=[])
    dup_1 = _seed_pending_item(
        factory,
        source_id=1,
        external_id="dup-pair-1",
        title="Релиз Python 3.14",
        body="Вышел релиз Python 3.14 с новым JIT.",
    )
    dup_2 = _seed_pending_item(
        factory,
        source_id=2,
        external_id="dup-pair-2",
        title="Релиз Python 3.14",
        body="Вышел релиз Python 3.14 с новым JIT.",
    )
    existing_item = _seed_pending_item(
        factory,
        source_id=1,
        external_id="existing-1",
        title="Старая новость",
        body="Содержимое существующего кластера.",
    )
    with factory() as session:
        existing_cluster = ContentCluster(title="Старый кластер", summary=None)
        session.add(existing_cluster)
        session.flush()
        session.add(
            ClusterItem(
                cluster_id=existing_cluster.id,
                feed_item_id=existing_item,
                is_primary=True,
            )
        )
        session.commit()
        existing_cluster_id = existing_cluster.id

    def _fake_cluster_feed(
        session: Session,
        *,
        write: bool = True,
        protected_cluster_ids: Any = (),
    ) -> None:
        assert write is True
        new_cluster = ContentCluster(title="Сырой кластер дублей", summary=None)
        session.add(new_cluster)
        session.flush()
        session.add_all(
            [
                ClusterItem(cluster_id=new_cluster.id, feed_item_id=dup_1, is_primary=True),
                ClusterItem(cluster_id=new_cluster.id, feed_item_id=dup_2, is_primary=False),
            ]
        )
        session.flush()

    monkeypatch.setattr("app.pipeline.personal_run.cluster_feed", _fake_cluster_feed)

    _reconcile_deferred_duplicates(factory, [dup_1, dup_2])

    with factory() as session:
        r1 = session.get(FeedItem, dup_1)
        r2 = session.get(FeedItem, dup_2)
        assert r1 is not None and r1.processing_status is ProcessingStatus.PENDING
        assert r2 is not None and r2.processing_status is ProcessingStatus.PENDING

        clusters = session.scalars(select(ContentCluster)).all()
        assert [c.id for c in clusters] == [existing_cluster_id]
        links = session.scalars(select(ClusterItem)).all()
        assert [(link.cluster_id, link.feed_item_id) for link in links] == [
            (existing_cluster_id, existing_item)
        ]


def test_normalize_and_cluster_source_batch_skips_cluster_feed_when_zero_normalized(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Если в батче источника normalized == 0, cluster_feed не должен вызываться."""
    factory = _make_factory()
    _seed_user(factory, source_ids=[10])

    cluster_calls: list[bool] = []

    def _forbid_cluster_feed(*_args: Any, **_kwargs: Any) -> Any:
        cluster_calls.append(True)
        raise AssertionError("cluster_feed не должен вызываться при normalized == 0")

    monkeypatch.setattr("app.pipeline.run.cluster_feed", _forbid_cluster_feed)
    caplog.set_level(logging.INFO, logger="app.pipeline.run")

    batch = normalize_and_cluster_source_batch(factory, source_id=10, limit=5)

    assert batch.normalize.processed == 0
    assert batch.clusters == []
    assert batch.unclustered == 0
    assert cluster_calls == []
    assert any("cluster_ms=0.0" in rec.getMessage() for rec in caplog.records)


def test_normalize_and_cluster_source_batch_runs_cluster_feed_for_preexisting_normalized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """При normalized == 0 и наличии NORMALIZED-записей cluster_feed должен выполниться."""
    factory = _make_factory()
    _seed_user(factory, source_ids=[10])
    existing_id = _seed_pending_item(
        factory,
        source_id=10,
        external_id="preexisting-norm-1",
        title="Оставшаяся нормализованная новость",
        body="Текст новости от предыдущего прерванного прогона",
    )
    with factory() as session:
        row = session.get(FeedItem, existing_id)
        assert row is not None
        row.processing_status = ProcessingStatus.NORMALIZED
        session.commit()

    cluster_calls: list[bool] = []
    from app.pipeline import run as pipeline_run_mod

    real_cluster_feed = pipeline_run_mod.cluster_feed

    def _spy_cluster_feed(*args: Any, **kwargs: Any) -> Any:
        cluster_calls.append(True)
        return real_cluster_feed(*args, **kwargs)

    monkeypatch.setattr("app.pipeline.run.cluster_feed", _spy_cluster_feed)

    batch = normalize_and_cluster_source_batch(factory, source_id=10, limit=5)

    assert batch.normalize.processed == 0
    assert len(cluster_calls) == 1
    assert batch.units == (("feed_item", existing_id),)


def test_streaming_normalize_and_cluster_runs_off_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """normalize_and_cluster_source_batch выполняется в to_thread и не блокирует AI-воркеры."""
    import threading

    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[1, 2], interests=["python"])
    _seed_pending_item(
        factory,
        source_id=1,
        external_id="offloop-1",
        title="Первая новость",
        body="Содержимое первой новости для AI-воркера",
    )
    _seed_pending_item(
        factory,
        source_id=2,
        external_id="offloop-2",
        title="Вторая новость",
        body="Содержимое второй новости для медленной кластеризации",
    )
    fake_redis = _FakeRedis()
    set_async_redis_client_override(fake_redis)

    main_thread_id = threading.get_ident()
    batch_thread_ids: list[int] = []
    source2_in_batch = threading.Event()
    ai_completed_during_source2 = threading.Event()
    real_batch = normalize_and_cluster_source_batch

    def _wrapped_batch(session_factory: sessionmaker[Session], *, source_id: int, **kwargs: Any):
        batch_thread_ids.append(threading.get_ident())
        if source_id == 2:
            source2_in_batch.set()
            # Ждём, пока AI-корутина на event loop завершит обработку карточки источника 1.
            # Если бы вызов блокировал event loop, ожидание протухло бы по таймауту.
            ai_completed_during_source2.wait(timeout=2.0)
        return real_batch(session_factory, source_id=source_id, **kwargs)

    async def _fake_parallel_sync(
        source_ids: Any, *, session_factory: Any = None, limit: int | None = None
    ):
        assert list(sorted(source_ids)) == [1, 2]
        yield SourceSyncResult(1, "telegram", "collected", fetched=1, saved=1)
        yield SourceSyncResult(2, "telegram", "collected", fetched=1, saved=1)

    async def _on_summarize(_unit_id: int) -> None:
        # Дожидаемся, пока источник 2 войдёт в блокирующий batch в отдельном потоке,
        # и подтверждаем, что event loop при этом свободен.
        for _ in range(40):
            if source2_in_batch.is_set():
                ai_completed_during_source2.set()
                return
            await asyncio.sleep(0.01)

    monkeypatch.setattr(
        "app.pipeline.personal_run.sync_sources_parallel_text_only",
        _fake_parallel_sync,
    )
    monkeypatch.setattr(
        "app.pipeline.personal_run.normalize_and_cluster_source_batch",
        _wrapped_batch,
    )

    try:
        result = asyncio.run(
            run_personal_pipeline(
                user_id,
                adapter=_OnboardingRunStateAdapter(user_id, 1),
                source_limit=5,
                ai_limit=10,
                enrichment_concurrency=2,
                empty_sources_status="skipped",
                stale_status="stale_generation",
                session_factory=factory,
                lock=FakeRunLock(),
                summarization_service=_FakeSummarizer(on_call=_on_summarize),  # type: ignore[arg-type]
                importance_service=_FakeImportance(delay=0.0),  # type: ignore[arg-type]
                direct_relevance_service=_FakeDirectRelevance(delay=0.0),  # type: ignore[arg-type]
                opinion_service=_SlowOpinionMustNotRun(),  # type: ignore[arg-type]
                dispatch=lambda _k, _u: None,
                on_unit_ready=lambda _k, _u: None,
            )
        )
    finally:
        set_async_redis_client_override(None)

    assert result.status == "completed"
    assert len(batch_thread_ids) == 2
    assert all(tid != main_thread_id for tid in batch_thread_ids)
    assert ai_completed_during_source2.is_set()
