"""Тесты pipeline-оркестратора, lock-backoff, fencing и Celery-задачи первичного запуска."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.analysis_metadata import summary_lineage_fingerprint
from app.ai.base import LLMError
from app.ai.dto import ImportanceInput, ImportanceResult, SummaryResult
from app.ai.importance import IMPORTANCE_AGGREGATION_VERSION, IMPORTANCE_WEIGHTS
from app.ai.repository import ContentUnitAnalysisRepository, SaveDisposition
from app.core.config import Settings
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus
from app.models.feed_item import FeedItem
from app.models.user_initial_run import UserInitialRun
from app.pipeline import onboarding_run
from app.pipeline.analysis import run_common_analysis
from app.pipeline.lock import PipelineLockBusy
from app.pipeline.onboarding_run import run_onboarding_initial_run
from app.processing.normalize import NormalizeStats
from app.services.collect import UserCollectResult
from app.services.onboarding_initial_run import ONBOARDING_INITIAL_RUN_TASK_NAME
from app.services.source_sync import SourceSyncResult
from app.services.user_relevance import (
    UserRelevanceOutcome,
    UserRelevanceService,
    UserRelevanceStatus,
)
from app.services.user_relevance_storage import ContentUnitRef
from app.workers import tasks
from app.workers.celery_app import build_beat_schedule, celery_app
from tests.fake_run_lock import FakeRunLock


@pytest.fixture(autouse=True)
def _stub_enrichment_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Не допускает реальных публикаций в брокер Redis из unit-тестов."""
    monkeypatch.setattr(tasks.enrich_content_unit_task, "delay", lambda _kind, _unit_id: None)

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


def _unit_fingerprint(unit: Any) -> str:
    body = "|".join(sorted(item.body_text for item in unit.feed_items))
    return _digest(f"{unit.kind}:{unit.id}:{body}")


def _summary_result(summary: str, fingerprint: str) -> SummaryResult:
    return SummaryResult(
        summary=summary,
        fingerprint=fingerprint,
        provider="test",
        preset="test",
    )


def _importance_result(summary: str) -> ImportanceResult:
    return ImportanceResult(
        scale_score=2.0,
        significance_score=1.0,
        reaction_score=0.5,
        total_score=3.5,
        weights=IMPORTANCE_WEIGHTS,
        aggregation_version=IMPORTANCE_AGGREGATION_VERSION,
        fingerprint=_digest(f"importance:{summary}"),
        provider="test",
        model="test",
    )


class _FakeSummarizer:
    def __init__(self, failing_ids: set[int] | None = None) -> None:
        self.calls: list[str] = []
        self.failing_ids = failing_ids or set()

    def validate_configuration(self) -> None:
        return None

    def requires_provider_call(
        self, unit: Any, *, prior_result: Any = None, force: bool = False
    ) -> bool:
        assert force is False
        return prior_result is None or prior_result.fingerprint != _unit_fingerprint(unit)

    async def summarize(self, unit: Any, *, prior_result: Any = None, force: bool = False) -> Any:
        fp = _unit_fingerprint(unit)
        if prior_result is not None and not force and prior_result.fingerprint == fp:
            return SimpleNamespace(result=prior_result, reused=True)
        self.calls.append(f"{unit.kind}:{unit.id}")
        if unit.id in self.failing_ids:
            raise LLMError("summary provider down")
        return SimpleNamespace(
            result=_summary_result(f"summary-{unit.kind}-{unit.id}", fp),
            reused=False,
        )


class _FakeImportance:
    def __init__(self, failing_ids: set[int] | None = None) -> None:
        self.calls: list[str] = []
        self.failing_ids = failing_ids or set()

    def validate_configuration(self) -> None:
        return None

    def requires_provider_call(
        self, data: Any, *, prior_result: Any = None, force: bool = False
    ) -> bool:
        assert force is False
        summary = data.summary if isinstance(data, ImportanceInput) else data["summary"]
        expected = _digest(f"importance:{summary}")
        return (
            prior_result is None
            or prior_result.fingerprint != expected
            or prior_result.aggregation_version != IMPORTANCE_AGGREGATION_VERSION
            or prior_result.weights != IMPORTANCE_WEIGHTS
        )

    async def score_importance(
        self, data: Any, *, prior_result: Any = None, force: bool = False
    ) -> Any:
        summary = data.summary if isinstance(data, ImportanceInput) else data["summary"]
        expected = _digest(f"importance:{summary}")
        if prior_result is not None and not force and prior_result.fingerprint == expected:
            return SimpleNamespace(result=prior_result, reused=True)
        self.calls.append(summary)
        return SimpleNamespace(result=_importance_result(summary), reused=False)


class _FakeOpinionService:
    def __init__(
        self,
        *,
        failing: set[tuple[str, int]] | None = None,
        raising: set[tuple[str, int]] | None = None,
    ) -> None:
        self.calls: list[tuple[str, int]] = []
        self.failing = failing or set()
        self.raising = raising or set()

    async def refresh_for_feed_item(self, feed_item_id: int) -> str:
        return await self._handle("feed_item", feed_item_id)

    async def refresh_for_cluster(self, cluster_id: int) -> str:
        return await self._handle("cluster", cluster_id)

    async def _handle(self, kind: str, unit_id: int) -> str:
        key = (kind, unit_id)
        self.calls.append(key)
        if key in self.raising:
            raise RuntimeError("opinion boom")
        if key in self.failing:
            return "failed"
        return "created"


class _FakeRelevanceService:
    def __init__(
        self,
        *,
        interests: list[str] | None = None,
        failing: set[tuple[str, int]] | None = None,
        on_score: Any = None,
    ) -> None:
        self.interests = list(interests or [])
        self.calls: list[tuple[int, str, int]] = []
        self.failing = failing or set()
        self.on_score = on_score

    def load_user_interests(self, user_id: int) -> list[str]:
        return list(self.interests)

    async def score_user_content_unit(
        self, user_id: int, kind: str, unit_id: int
    ) -> UserRelevanceOutcome:
        self.calls.append((user_id, kind, unit_id))
        if self.on_score is not None:
            self.on_score(user_id, kind, unit_id)
        if (kind, unit_id) in self.failing:
            return UserRelevanceOutcome(
                user_id=user_id,
                kind=kind,
                unit_id=unit_id,
                status=UserRelevanceStatus.FAILED,
                error="provider error",
            )
        return UserRelevanceOutcome(
            user_id=user_id,
            kind=kind,
            unit_id=unit_id,
            status=UserRelevanceStatus.CURRENT,
            reused=False,
        )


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
    email: str = "user@example.com",
    source_ids: list[int] | None = None,
    interests: list[str] | None = None,
    status: str = "queued",
    generation: int = 1,
) -> int:
    with factory() as session:
        session.execute(
            text("INSERT INTO users (email, password_hash) VALUES (:e, 'hash')"),
            {"e": email},
        )
        user_id = int(
            session.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": email})
        )
        for sid in source_ids or []:
            exists = session.scalar(
                text("SELECT id FROM sources WHERE id = :id"), {"id": sid}
            )
            if exists is None:
                session.execute(
                    text(
                        "INSERT INTO sources (id, type, name, canonical_url) "
                        "VALUES (:id, 'telegram', :name, :url)"
                    ),
                    {"id": sid, "name": f"src-{sid}", "url": f"https://t.me/src_{sid}"},
                )
            session.execute(
                text(
                    "INSERT INTO user_sources (user_id, source_id, enabled) "
                    "VALUES (:uid, :sid, 1)"
                ),
                {"uid": user_id, "sid": sid},
            )
        for interest in interests or []:
            session.execute(
                text("INSERT INTO user_interests (user_id, text) VALUES (:uid, :t)"),
                {"uid": user_id, "t": interest},
            )
        session.add(
            UserInitialRun(
                user_id=user_id,
                status=status,
                generation=generation,
                sources_total=len(source_ids or []),
                queued_at=datetime.now(UTC).replace(tzinfo=None),
                updated_at=datetime.now(UTC).replace(tzinfo=None),
            )
        )
        session.commit()
    return user_id


def _seed_source(factory: sessionmaker[Session], source_id: int) -> None:
    with factory() as session:
        exists = session.scalar(
            text("SELECT id FROM sources WHERE id = :id"), {"id": source_id}
        )
        if exists is None:
            session.execute(
                text(
                    "INSERT INTO sources (id, type, name, canonical_url) "
                    "VALUES (:id, 'telegram', :name, :url)"
                ),
                {
                    "id": source_id,
                    "name": f"src-{source_id}",
                    "url": f"https://t.me/src_{source_id}",
                },
            )
            session.commit()


def _seed_item(
    factory: sessionmaker[Session],
    *,
    source_id: int,
    external_id: str,
    body_text: str,
    status: ProcessingStatus = ProcessingStatus.NORMALIZED,
) -> int:
    _seed_source(factory, source_id)
    with factory() as session:
        item = FeedItem(
            source_id=source_id,
            external_id=external_id,
            title=f"Title {external_id}",
            body_text=body_text,
            original_url=f"https://example.com/{external_id}",
            processing_status=status,
        )
        session.add(item)
        session.commit()
        return item.id


def _seed_cluster(
    factory: sessionmaker[Session],
    *,
    item_ids: list[int],
    title: str = "Cluster",
) -> int:
    with factory() as session:
        cluster = ContentCluster(title=title)
        session.add(cluster)
        session.flush()
        for idx, item_id in enumerate(item_ids):
            session.add(
                ClusterItem(
                    cluster_id=cluster.id,
                    feed_item_id=item_id,
                    is_primary=idx == 0,
                )
            )
        session.commit()
        return cluster.id


def _mark_fully_analyzed(
    factory: sessionmaker[Session],
    *,
    kind: str,
    unit_id: int,
    with_receipt: bool = True,
) -> None:
    repo = ContentUnitAnalysisRepository()
    with factory() as session:
        snapshot = repo.load_snapshot(session, kind=kind, unit_id=unit_id)
        assert snapshot is not None
        fp = _unit_fingerprint(snapshot.unit)
        summary = _summary_result(f"cached-{kind}-{unit_id}", fp)
        importance = _importance_result(summary.summary)
        assert (
            repo.save_summary(
                session,
                kind=kind,
                unit_id=unit_id,
                expected_input_fingerprint=snapshot.input_fingerprint,
                result=summary,
            )
            is SaveDisposition.CURRENT
        )
        assert (
            repo.save_importance(
                session,
                kind=kind,
                unit_id=unit_id,
                expected_input_fingerprint=snapshot.input_fingerprint,
                expected_summary_lineage_fingerprint=summary_lineage_fingerprint(summary),
                result=importance,
            )
            is SaveDisposition.CURRENT
        )
        assert repo.mark_unit_processed(
            session,
            kind=kind,
            unit_id=unit_id,
            expected_input_fingerprint=snapshot.input_fingerprint,
            expected_summary=summary,
            expected_importance=importance,
        )
        if with_receipt:
            assert repo.mark_relevance_dispatched(
                session,
                kind=kind,
                unit_id=unit_id,
                expected_input_fingerprint=snapshot.input_fingerprint,
                expected_summary_lineage_fingerprint=summary_lineage_fingerprint(summary),
            )
        session.commit()


def _get_run(factory: sessionmaker[Session], user_id: int) -> UserInitialRun:
    with factory() as session:
        row = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == user_id))
        assert row is not None
        return row


def _patch_stages(
    monkeypatch: pytest.MonkeyPatch,
    *,
    collect_outcomes: list[SourceSyncResult] | None = None,
    collect_calls: list[dict[str, Any]] | None = None,
    normalize_stats: NormalizeStats | None = None,
    on_collect: Any = None,
    on_normalize: Any = None,
    collect_exc: Exception | None = None,
) -> None:
    async def fake_collect(identifier: str, *, session_factory=None, limit=None):
        if collect_calls is not None:
            collect_calls.append({"identifier": identifier, "limit": limit})
        if on_collect is not None:
            on_collect(identifier, limit)
        if collect_exc is not None:
            raise collect_exc
        return UserCollectResult(
            user_id=int(identifier),
            email="u@example.com",
            outcomes=list(collect_outcomes or []),
        )

    def fake_normalize(session_factory, *, limit=None, dry_run=False, source_ids=None):
        if on_normalize is not None:
            on_normalize(limit, dry_run)
        return (normalize_stats or NormalizeStats(processed=0, failed=0, skipped=0), [], 0)

    monkeypatch.setattr(onboarding_run, "collect_for_user", fake_collect)
    monkeypatch.setattr(onboarding_run, "_normalize_and_cluster", fake_normalize)


def test_task_registered_and_beat_schedule_stays_empty() -> None:
    """On-demand задача зарегистрирована, но отсутствует в Beat при любом флаге."""
    assert ONBOARDING_INITIAL_RUN_TASK_NAME in celery_app.tasks
    disabled_schedule = build_beat_schedule(Settings(scheduled_pipeline_enabled=False))
    assert "shared-pipeline" not in disabled_schedule
    assert "comments-refresh-staged" not in disabled_schedule
    assert all(
        entry["task"] != ONBOARDING_INITIAL_RUN_TASK_NAME for entry in disabled_schedule.values()
    )
    assert (
        build_beat_schedule(
            Settings(scheduled_pipeline_enabled=False, guest_cleanup_enabled=False)
        )
        == {}
    )
    enabled_schedule = build_beat_schedule(Settings(scheduled_pipeline_enabled=True))
    assert all(
        entry["task"] != ONBOARDING_INITIAL_RUN_TASK_NAME for entry in enabled_schedule.values()
    )


def test_run_common_analysis_source_ids_scoping_and_cross_source_cluster() -> None:
    """Фильтр source_ids отбирает только единицы пользователя (включая смешанный кластер)."""
    factory = _make_factory()
    own_item = _seed_item(factory, source_id=1, external_id="own-1", body_text="own body")
    other_item = _seed_item(factory, source_id=2, external_id="other-1", body_text="other body")
    mixed_own = _seed_item(factory, source_id=1, external_id="mix-own", body_text="mix 1")
    mixed_other = _seed_item(factory, source_id=2, external_id="mix-other", body_text="mix 2")
    mixed_cluster = _seed_cluster(factory, item_ids=[mixed_own, mixed_other])
    other_a = _seed_item(factory, source_id=2, external_id="oa", body_text="oa")
    other_b = _seed_item(factory, source_id=2, external_id="ob", body_text="ob")
    other_cluster = _seed_cluster(factory, item_ids=[other_a, other_b])

    summarizer = _FakeSummarizer()
    importance = _FakeImportance()
    dispatched: list[tuple[str, int]] = []

    empty_stats = asyncio.run(
        run_common_analysis(
            session_factory=factory,
            source_ids=set(),
            summarization_service=summarizer,  # type: ignore[arg-type]
            importance_service=importance,  # type: ignore[arg-type]
            dispatch=lambda kind, uid: dispatched.append((kind, uid)),
        )
    )
    assert empty_stats.selected == 0
    assert summarizer.calls == []

    stats = asyncio.run(
        run_common_analysis(
            session_factory=factory,
            source_ids={1},
            summarization_service=summarizer,  # type: ignore[arg-type]
            importance_service=importance,  # type: ignore[arg-type]
            dispatch=lambda kind, uid: dispatched.append((kind, uid)),
        )
    )
    assert stats.selected == 2
    assert stats.succeeded == 2
    assert set(dispatched) == {("cluster", mixed_cluster), ("feed_item", own_item)}
    assert ("feed_item", other_item) not in dispatched
    assert ("cluster", other_cluster) not in dispatched

    # Без source_ids сохраняется прежний глобальный обход оставшихся единиц.
    global_dispatched: list[tuple[str, int]] = []
    global_stats = asyncio.run(
        run_common_analysis(
            session_factory=factory,
            source_ids=None,
            summarization_service=summarizer,  # type: ignore[arg-type]
            importance_service=importance,  # type: ignore[arg-type]
            dispatch=lambda kind, uid: global_dispatched.append((kind, uid)),
        )
    )
    assert global_stats.selected == 2
    assert set(global_dispatched) == {("cluster", other_cluster), ("feed_item", other_item)}


def test_exclude_user_ids_prevents_duplicate_async_relevance_dispatch() -> None:
    """exclude_user_ids исключает текущего пользователя без влияния на остальных."""
    scheduled: list[tuple[int, str, int]] = []

    class _Catalog:
        def resolve_unit(self, kind: str, unit_id: int) -> ContentUnitRef:
            return ContentUnitRef(kind="feed_item", unit_id=unit_id)

        def unit_source_ids(self, ref: ContentUnitRef) -> list[int]:
            return [10]

        def eligible_user_ids(self, source_ids: list[int]) -> list[int]:
            return [1, 2, 3]

    class _Scheduler:
        def schedule_content_unit(self, *, user_id: int, kind: str, unit_id: int) -> None:
            scheduled.append((user_id, kind, unit_id))

        def schedule_user_recalculation(self, *, user_id: int) -> None:
            return None

        def schedule_source_recalculation(self, *, user_id: int, source_id: int) -> None:
            return None

    service = UserRelevanceService(
        session_factory=lambda: None,  # type: ignore[arg-type,return-value]
        relevance_service_factory=lambda: None,  # type: ignore[arg-type,return-value]
        repository=None,  # type: ignore[arg-type]
        catalog=_Catalog(),  # type: ignore[arg-type]
        scheduler=_Scheduler(),
    )

    all_users = service.score_content_unit_for_eligible_users("feed_item", 7)
    assert all_users == [1, 2, 3]

    scheduled.clear()
    others = service.score_content_unit_for_eligible_users(
        "feed_item", 7, exclude_user_ids={2}
    )
    assert others == [1, 3]
    assert scheduled == [(1, "feed_item", 7), (3, "feed_item", 7)]


def test_onboarding_run_reuses_shared_ai_and_respects_5_15_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Переиспользование готовых единиц даёт 0 платных AI-вызовов и соблюдает лимиты 5/15."""
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10], interests=["postgres"])
    # Создаём 18 готовых публикаций у источника пользователя и 5 у чужого источника.
    for idx in range(18):
        item_id = _seed_item(
            factory,
            source_id=10,
            external_id=f"shared-{idx}",
            body_text=f"shared body {idx}",
        )
        _mark_fully_analyzed(factory, kind="feed_item", unit_id=item_id, with_receipt=True)
    for idx in range(5):
        _seed_item(
            factory,
            source_id=99,
            external_id=f"foreign-{idx}",
            body_text=f"foreign body {idx}",
        )

    collect_calls: list[dict[str, Any]] = []
    _patch_stages(
        monkeypatch,
        collect_calls=collect_calls,
        collect_outcomes=[SourceSyncResult(10, "telegram", "collected", fetched=5, saved=5)],
    )
    summarizer = _FakeSummarizer()
    importance = _FakeImportance()
    opinion = _FakeOpinionService()
    status_during_relevance: list[str] = []

    def _check_status_before_completed(_uid: int, _kind: str, _unit_id: int) -> None:
        status_during_relevance.append(_get_run(factory, user_id).status)

    relevance = _FakeRelevanceService(
        interests=["postgres"],
        on_score=_check_status_before_completed,
    )
    lock = FakeRunLock()

    enrichment_dispatched: list[tuple[str, int]] = []
    monkeypatch.setattr(
        tasks.enrich_content_unit_task,
        "delay",
        lambda kind, unit_id: enrichment_dispatched.append((kind, unit_id)),
    )

    result = asyncio.run(
        run_onboarding_initial_run(
            user_id,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=lock,
            summarization_service=summarizer,  # type: ignore[arg-type]
            importance_service=importance,  # type: ignore[arg-type]
            opinion_service=opinion,  # type: ignore[arg-type]
            relevance_service=relevance,  # type: ignore[arg-type]
        )
    )

    assert collect_calls == [{"identifier": str(user_id), "limit": 5}]
    assert summarizer.calls == []
    assert importance.calls == []
    assert result.status == "completed"
    assert result.reason_code is None
    assert result.items_analyzed == 0
    assert result.items_reused == 15
    assert opinion.calls == []
    assert len(enrichment_dispatched) == 15
    assert len(relevance.calls) == 15
    assert status_during_relevance and all(s == "running" for s in status_during_relevance)

    row = _get_run(factory, user_id)
    assert row.status == "completed"
    assert row.items_analyzed == 0
    assert row.items_reused == 15
    assert row.sources_total == 1
    assert row.sources_processed == 1
    assert row.sources_failed == 0
    assert row.items_collected == 5
    assert lock.acquired == 1 and lock.released == 1


def test_onboarding_run_dispatches_other_users_excluding_current_and_skips_relevance_no_interests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Без интересов relevance пропускается, а dispatch исключает текущего пользователя."""
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10], interests=[])
    item_id = _seed_item(factory, source_id=10, external_id="fresh-1", body_text="fresh body")

    dispatched: list[tuple[str, int, list[int] | None]] = []

    def fake_delay(kind: str, unit_id: int, exclude_user_ids: list[int] | None = None):
        dispatched.append((kind, unit_id, exclude_user_ids))

    enrichment_dispatched: list[tuple[str, int]] = []
    monkeypatch.setattr(tasks.score_content_unit_for_eligible_users_task, "delay", fake_delay)
    monkeypatch.setattr(
        tasks.enrich_content_unit_task,
        "delay",
        lambda kind, unit_id: enrichment_dispatched.append((kind, unit_id)),
    )
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(10, "telegram", "collected", fetched=1, saved=1)],
    )
    summarizer = _FakeSummarizer()
    importance = _FakeImportance()
    opinion = _FakeOpinionService()
    relevance = _FakeRelevanceService(interests=[])

    result = asyncio.run(
        run_onboarding_initial_run(
            user_id,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=summarizer,  # type: ignore[arg-type]
            importance_service=importance,  # type: ignore[arg-type]
            opinion_service=opinion,  # type: ignore[arg-type]
            relevance_service=relevance,  # type: ignore[arg-type]
        )
    )

    assert result.status == "completed"
    assert result.items_analyzed == 1
    assert result.items_reused == 0
    assert dispatched == [("feed_item", item_id, [user_id])]
    assert opinion.calls == []
    assert enrichment_dispatched == [("feed_item", item_id)]
    assert relevance.calls == []


def test_onboarding_run_zero_active_sources_skips_without_lock_or_ai(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[])
    collect_calls: list[dict[str, Any]] = []
    _patch_stages(monkeypatch, collect_calls=collect_calls)
    lock = FakeRunLock()
    summarizer = _FakeSummarizer()

    result = asyncio.run(
        run_onboarding_initial_run(
            user_id,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=lock,
            summarization_service=summarizer,  # type: ignore[arg-type]
        )
    )
    assert result.status == "skipped"
    assert result.reason_code == "no_active_sources"
    assert lock.acquired == 0
    assert collect_calls == []
    assert summarizer.calls == []


def test_outcome_all_sources_failed_and_partial_source_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    uid_all = _seed_user(factory, email="all@example.com", source_ids=[1, 2])
    _patch_stages(
        monkeypatch,
        collect_outcomes=[
            SourceSyncResult(1, "telegram", "failed", reason="timeout"),
            SourceSyncResult(2, "telegram", "failed", reason="timeout"),
        ],
    )
    res_all = asyncio.run(
        run_onboarding_initial_run(
            uid_all,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
        )
    )
    assert res_all.status == "failed"
    assert res_all.reason_code == "all_sources_failed"
    assert res_all.sources_failed == 2

    uid_partial = _seed_user(factory, email="partial@example.com", source_ids=[3, 4])
    _patch_stages(
        monkeypatch,
        collect_outcomes=[
            SourceSyncResult(3, "telegram", "collected", fetched=2, saved=2),
            SourceSyncResult(4, "telegram", "failed", reason="timeout"),
        ],
    )
    res_partial = asyncio.run(
        run_onboarding_initial_run(
            uid_partial,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=_FakeOpinionService(),  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(),  # type: ignore[arg-type]
        )
    )
    assert res_partial.status == "completed_with_warnings"
    assert res_partial.reason_code == "partial_source_failure"
    assert res_partial.sources_processed == 1
    assert res_partial.sources_failed == 1


def test_outcome_ai_provider_failed_and_partial_ai_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    uid_fail = _seed_user(factory, email="aifail@example.com", source_ids=[10])
    bad_item = _seed_item(factory, source_id=10, external_id="bad-1", body_text="bad body")
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(10, "telegram", "collected", fetched=1, saved=1)],
    )
    res_fail = asyncio.run(
        run_onboarding_initial_run(
            uid_fail,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(failing_ids={bad_item}),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            dispatch=lambda _k, _u: None,
        )
    )
    assert res_fail.status == "failed"
    assert res_fail.reason_code == "ai_provider_failed"

    uid_partial = _seed_user(factory, email="aipartial@example.com", source_ids=[11])
    _seed_item(factory, source_id=11, external_id="ok-2", body_text="ok body")
    bad_item_2 = _seed_item(factory, source_id=11, external_id="bad-2", body_text="bad body 2")
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(11, "telegram", "collected", fetched=2, saved=2)],
    )
    res_partial = asyncio.run(
        run_onboarding_initial_run(
            uid_partial,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(failing_ids={bad_item_2}),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=_FakeOpinionService(),  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(),  # type: ignore[arg-type]
            dispatch=lambda _k, _u: None,
        )
    )
    assert res_partial.status == "completed_with_warnings"
    assert res_partial.reason_code == "partial_ai_failure"


def test_outcome_partial_enrichment_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _make_factory()
    uid_op = _seed_user(factory, email="op@example.com", source_ids=[20])
    item_op = _seed_item(factory, source_id=20, external_id="op-1", body_text="op body")
    _mark_fully_analyzed(factory, kind="feed_item", unit_id=item_op, with_receipt=True)
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(20, "telegram", "collected", fetched=1, saved=1)],
    )
    enrichment_dispatched: list[tuple[str, int]] = []
    monkeypatch.setattr(
        tasks.enrich_content_unit_task,
        "delay",
        lambda kind, unit_id: enrichment_dispatched.append((kind, unit_id)),
    )
    opinion_op = _FakeOpinionService(failing={("feed_item", item_op)})
    res_op = asyncio.run(
        run_onboarding_initial_run(
            uid_op,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=opinion_op,  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(),  # type: ignore[arg-type]
        )
    )
    assert res_op.status == "completed"
    assert res_op.reason_code is None
    assert res_op.opinion_failed == 0
    assert opinion_op.calls == []
    assert enrichment_dispatched == [("feed_item", item_op)]

    uid_rel = _seed_user(
        factory, email="rel@example.com", source_ids=[21], interests=["python"]
    )
    item_rel = _seed_item(factory, source_id=21, external_id="rel-1", body_text="rel body")
    _mark_fully_analyzed(factory, kind="feed_item", unit_id=item_rel, with_receipt=True)
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(21, "telegram", "collected", fetched=1, saved=1)],
    )
    res_rel = asyncio.run(
        run_onboarding_initial_run(
            uid_rel,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=_FakeOpinionService(),  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(
                interests=["python"], failing={("feed_item", item_rel)}
            ),  # type: ignore[arg-type]
        )
    )
    assert res_rel.status == "completed_with_warnings"
    assert res_rel.reason_code == "partial_enrichment_failure"
    assert res_rel.relevance_failed == 1


def test_lock_lost_and_internal_error_record_failed_without_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    uid_lost = _seed_user(factory, email="lost@example.com", source_ids=[30])
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(30, "telegram", "collected", fetched=1, saved=1)],
    )
    res_lost = asyncio.run(
        run_onboarding_initial_run(
            uid_lost,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(lost_after=0),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
        )
    )
    assert res_lost.status == "failed"
    assert res_lost.reason_code == "lock_lost"
    assert _get_run(factory, uid_lost).reason_code == "lock_lost"

    uid_err = _seed_user(factory, email="err@example.com", source_ids=[31])
    _patch_stages(monkeypatch, collect_exc=RuntimeError("secret database detail"))
    res_err = asyncio.run(
        run_onboarding_initial_run(
            uid_err,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
        )
    )
    assert res_err.status == "failed"
    assert res_err.reason_code == "internal_error"
    assert "secret" not in json.dumps(res_err.as_dict())


def test_lock_busy_task_backoff_and_exhaustion(monkeypatch: pytest.MonkeyPatch) -> None:
    """PipelineLockBusy даёт ограниченный экспоненциальный backoff до lock_busy_exhausted."""
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[40])
    stale_updated = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=100)
    with factory() as session:
        row = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == user_id))
        assert row is not None
        row.updated_at = stale_updated
        session.commit()

    async def always_busy(*_args, **_kwargs):
        raise PipelineLockBusy("busy")

    monkeypatch.setattr(tasks, "run_onboarding_initial_run", always_busy)
    monkeypatch.setattr(tasks, "_default_session_factory", lambda: factory)
    monkeypatch.setattr(tasks, "get_settings", Settings)

    recorded_countdowns: list[int] = []

    class _RetrySignal(Exception):
        pass

    class _FakeTask:
        def __init__(self, retries: int) -> None:
            self.request = SimpleNamespace(id=f"task-{retries}", retries=retries)

        def retry(self, *, exc=None, countdown=None, max_retries=None):
            assert isinstance(exc, PipelineLockBusy)
            assert max_retries == 5
            recorded_countdowns.append(countdown)
            return _RetrySignal()

    for attempt in range(5):
        fake_self = _FakeTask(attempt)
        with pytest.raises(_RetrySignal):
            tasks.run_onboarding_initial_run_task.run.__func__(fake_self, user_id, 1)
        row = _get_run(factory, user_id)
        assert row.status == "queued"
        assert row.reason_code == "waiting_for_lock"
        assert row.lock_retry_count == attempt + 1
        assert row.updated_at > stale_updated

    assert recorded_countdowns == [15, 30, 60, 120, 120]

    # На 6-й попытке (retries == 5) лимит исчерпан: фиксируется failed/lock_busy_exhausted.
    exhausted = tasks.run_onboarding_initial_run_task.run.__func__(_FakeTask(5), user_id, 1)
    assert exhausted["status"] == "failed"
    assert exhausted["reason_code"] == "lock_busy_exhausted"
    row = _get_run(factory, user_id)
    assert row.status == "failed"
    assert row.reason_code == "lock_busy_exhausted"
    assert row.lock_retry_count == 5


def test_stale_generation_worker_exits_without_mutations_or_ai(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Зомби-воркер со старым generation не трогает новую попытку и не вызывает AI."""
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[50], generation=2, status="queued")
    collect_calls: list[dict[str, Any]] = []
    _patch_stages(
        monkeypatch,
        collect_calls=collect_calls,
        collect_outcomes=[SourceSyncResult(50, "telegram", "collected", fetched=1, saved=1)],
    )
    lock = FakeRunLock()
    summarizer = _FakeSummarizer()

    pre_result = asyncio.run(
        run_onboarding_initial_run(
            user_id,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=lock,
            summarization_service=summarizer,  # type: ignore[arg-type]
        )
    )
    assert pre_result.status == "stale_generation"
    assert lock.acquired == 0
    assert collect_calls == []
    assert summarizer.calls == []
    assert _get_run(factory, user_id).generation == 2

    # Проверка вытеснения поколения прямо во время выполнения сбора.
    uid_mid = _seed_user(factory, email="mid@example.com", source_ids=[51], generation=1)

    def _bump_generation(_identifier: str, _limit: int | None) -> None:
        with factory() as session:
            row = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == uid_mid))
            assert row is not None
            row.generation = 2
            row.status = "queued"
            session.commit()

    _patch_stages(
        monkeypatch,
        on_collect=_bump_generation,
        collect_outcomes=[SourceSyncResult(51, "telegram", "collected", fetched=1, saved=1)],
    )
    mid_result = asyncio.run(
        run_onboarding_initial_run(
            uid_mid,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=summarizer,  # type: ignore[arg-type]
        )
    )
    assert mid_result.status == "stale_generation"
    assert summarizer.calls == []
    row_mid = _get_run(factory, uid_mid)
    assert row_mid.generation == 2
    assert row_mid.status == "queued"

    # Проверка stale_generation в ветке PipelineLockBusy Celery-задачи.
    async def busy(*_args, **_kwargs):
        raise PipelineLockBusy("busy")

    monkeypatch.setattr(tasks, "run_onboarding_initial_run", busy)
    monkeypatch.setattr(tasks, "_default_session_factory", lambda: factory)
    monkeypatch.setattr(tasks, "get_settings", Settings)
    retried: list[int] = []
    fake_self = SimpleNamespace(
        request=SimpleNamespace(id="zombie", retries=0),
        retry=lambda **kwargs: retried.append(1),
    )
    busy_stale = tasks.run_onboarding_initial_run_task.run.__func__(fake_self, uid_mid, 1)
    assert busy_stale["status"] == "stale_generation"
    assert retried == []


def test_lock_lost_is_not_retried_by_pipeline_and_raises_no_celery_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PipelineLockLost не вызывает retry внутри Celery-задачи."""
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[60])

    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(60, "telegram", "collected", fetched=1, saved=1)],
    )
    res = asyncio.run(
        run_onboarding_initial_run(
            user_id,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(lost_after=0),
        )
    )
    assert res.status == "failed"
    assert res.reason_code == "lock_lost"

    async def return_failed(*_args, **_kwargs):
        return res

    monkeypatch.setattr(tasks, "run_onboarding_initial_run", return_failed)
    retried: list[int] = []
    fake_self = SimpleNamespace(
        request=SimpleNamespace(id="t-lock-lost", retries=0),
        retry=lambda **kwargs: retried.append(1),
    )
    payload = tasks.run_onboarding_initial_run_task.run.__func__(fake_self, user_id, 1)
    assert payload["status"] == "failed"
    assert payload["reason_code"] == "lock_lost"
    assert retried == []


def test_partial_normalize_failure_and_opinion_exception_warn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Частичный сбой нормализации и исключение opinion фиксируются предупреждением."""
    factory = _make_factory()
    uid_norm = _seed_user(factory, email="norm@example.com", source_ids=[70])
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(70, "telegram", "collected", fetched=1, saved=1)],
        normalize_stats=NormalizeStats(processed=1, failed=1, skipped=0),
    )
    res_norm = asyncio.run(
        run_onboarding_initial_run(
            uid_norm,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=_FakeOpinionService(),  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(),  # type: ignore[arg-type]
        )
    )
    assert res_norm.status == "completed_with_warnings"
    assert res_norm.reason_code == "partial_ai_failure"

    uid_exc = _seed_user(factory, email="opexc@example.com", source_ids=[71])
    item_exc = _seed_item(factory, source_id=71, external_id="op-exc", body_text="op exc body")
    _mark_fully_analyzed(factory, kind="feed_item", unit_id=item_exc, with_receipt=True)
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(71, "telegram", "collected", fetched=1, saved=1)],
    )
    enrichment_dispatched: list[tuple[str, int]] = []
    monkeypatch.setattr(
        tasks.enrich_content_unit_task,
        "delay",
        lambda kind, unit_id: enrichment_dispatched.append((kind, unit_id)),
    )
    opinion_exc = _FakeOpinionService(raising={("feed_item", item_exc)})
    res_exc = asyncio.run(
        run_onboarding_initial_run(
            uid_exc,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=opinion_exc,  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(),  # type: ignore[arg-type]
        )
    )
    assert res_exc.status == "completed"
    assert res_exc.reason_code is None
    assert res_exc.opinion_failed == 0
    assert opinion_exc.calls == []
    assert enrichment_dispatched == [("feed_item", item_exc)]


def test_onboarding_run_normalizes_user_items_despite_foreign_pending_backlog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Чужой PENDING-backlog (включая битую запись) не вытесняет и не ломает прогон пользователя."""
    factory = _make_factory()
    user_id = _seed_user(factory, email="scoped-norm@example.com", source_ids=[200], interests=[])
    _seed_source(factory, 999)

    foreign_ids: list[int] = []
    with factory() as session:
        for idx in range(10):
            bad = idx == 0
            foreign = FeedItem(
                source_id=999,
                external_id=f"foreign-pending-{idx}",
                title=f"Foreign {idx}",
                body_text="" if bad else f"foreign body {idx}",
                original_url="" if bad else f"https://foreign.example/{idx}",
                raw_payload=["not-a-dict"]
                if bad
                else {
                    "title": f"Foreign {idx}",
                    "body": f"foreign body {idx}",
                    "url": f"https://foreign.example/{idx}",
                },
                processing_status=ProcessingStatus.PENDING,
            )
            session.add(foreign)
            session.flush()
            foreign_ids.append(foreign.id)

        own = FeedItem(
            source_id=200,
            external_id="own-pending-1",
            title="Raw own title",
            body_text="raw own body",
            original_url="https://own.example/1",
            raw_payload={
                "title": "Normalized own title",
                "body": "Normalized own body text",
                "url": "https://own.example/1",
            },
            processing_status=ProcessingStatus.PENDING,
        )
        session.add(own)
        session.commit()
        own_id = own.id

    async def fake_collect(identifier: str, *, session_factory=None, limit=None):
        return UserCollectResult(
            user_id=int(identifier),
            email="scoped-norm@example.com",
            outcomes=[SourceSyncResult(200, "telegram", "collected", fetched=1, saved=1)],
        )

    # Мокаем только сбор и внешние AI-провайдеры; _normalize_and_cluster работает реально.
    monkeypatch.setattr(onboarding_run, "collect_for_user", fake_collect)
    summarizer = _FakeSummarizer()
    importance = _FakeImportance()
    opinion = _FakeOpinionService()
    relevance = _FakeRelevanceService(interests=[])

    enrichment_dispatched: list[tuple[str, int]] = []
    monkeypatch.setattr(
        tasks.enrich_content_unit_task,
        "delay",
        lambda kind, unit_id: enrichment_dispatched.append((kind, unit_id)),
    )

    result = asyncio.run(
        run_onboarding_initial_run(
            user_id,
            1,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=summarizer,  # type: ignore[arg-type]
            importance_service=importance,  # type: ignore[arg-type]
            opinion_service=opinion,  # type: ignore[arg-type]
            relevance_service=relevance,  # type: ignore[arg-type]
            dispatch=lambda _k, _u: None,
        )
    )

    assert result.status == "completed"
    assert result.reason_code is None
    assert result.items_analyzed == 1
    assert summarizer.calls == [f"feed_item:{own_id}"]
    assert opinion.calls == []
    assert enrichment_dispatched == [("feed_item", own_id)]

    with factory() as session:
        own_row = session.get(FeedItem, own_id)
        assert own_row is not None
        assert own_row.processing_status is ProcessingStatus.PROCESSED
        assert own_row.title == "Normalized own title"
        assert own_row.body_text == "Normalized own body text"
        assert own_row.content_hash is not None

        foreign_statuses = {
            fid: session.get(FeedItem, fid).processing_status  # type: ignore[union-attr]
            for fid in foreign_ids
        }
        assert all(status is ProcessingStatus.PENDING for status in foreign_statuses.values())


def test_score_eligible_users_task_forwards_exclude_user_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Celery-задача score_content_unit_for_eligible_users прокидывает exclude_user_ids."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    class _FakeService:
        def score_content_unit_for_eligible_users(self, *args: Any, **kwargs: Any) -> list[int]:
            calls.append((args, kwargs))
            return [2]

    monkeypatch.setattr(tasks, "build_default_service", _FakeService)

    assert tasks.score_content_unit_for_eligible_users_task("feed_item", 5) == [2]
    assert tasks.score_content_unit_for_eligible_users_task(
        "feed_item", 5, exclude_user_ids=[1]
    ) == [2]
    assert calls == [
        (("feed_item", 5), {}),
        (("feed_item", 5), {"exclude_user_ids": [1]}),
    ]
