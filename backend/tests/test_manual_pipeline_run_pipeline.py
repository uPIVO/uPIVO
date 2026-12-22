"""Интеграционные, негативные и concurrency-тесты ручного запуска пайплайна."""

from __future__ import annotations

import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.analysis_metadata import summary_lineage_fingerprint
from app.ai.base import LLMError
from app.ai.dto import ImportanceInput, ImportanceResult, SummaryResult
from app.ai.importance import IMPORTANCE_AGGREGATION_VERSION, IMPORTANCE_WEIGHTS
from app.ai.repository import ContentUnitAnalysisRepository, SaveDisposition
from app.core.config import Settings
from app.models.enums import ProcessingStatus
from app.models.feed_item import FeedItem
from app.models.user_initial_run import UserInitialRun
from app.models.user_manual_run import UserManualRun
from app.pipeline import manual_run
from app.pipeline.lock import PipelineLockBusy, PipelineLockLost
from app.pipeline.manual_run import run_manual_pipeline_run
from app.processing.normalize import NormalizeStats
from app.services import manual_pipeline_run as service_module
from app.services.collect import UserCollectResult
from app.services.manual_pipeline_run import (
    MANUAL_PIPELINE_RUN_TASK_NAME,
    ManualRunBlockedError,
    claim_manual_run,
    finalize_manual_run,
    get_manual_run_status,
    record_manual_run_lock_retry,
    touch_manual_run_heartbeat,
    trigger_manual_run,
)
from app.services.source_sync import SourceSyncResult
from app.services.user_relevance import UserRelevanceOutcome, UserRelevanceStatus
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
    "CREATE TABLE user_manual_runs ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
    "status VARCHAR(32) NOT NULL CHECK ("
    "status IN ('queued', 'running', 'completed', 'completed_with_warnings', 'failed')), "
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
    "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "CHECK (lock_retry_count >= 0 AND sources_total >= 0 AND sources_processed >= 0 "
    "AND sources_failed >= 0 AND items_collected >= 0 AND items_analyzed >= 0 "
    "AND items_reused >= 0 AND scores_updated >= 0))",
    "CREATE UNIQUE INDEX uq_user_manual_runs_one_active_per_user "
    "ON user_manual_runs (user_id) WHERE status IN ('queued', 'running')",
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


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _digest(seed: str) -> str:
    return f"v1:{hashlib.sha256(seed.encode()).hexdigest()}"


def _unit_fingerprint(unit: Any) -> str:
    body = "|".join(sorted(item.body_text for item in unit.feed_items))
    return _digest(f"{unit.kind}:{unit.id}:{body}")


def _summary_result(summary: str, fingerprint: str) -> SummaryResult:
    return SummaryResult(summary=summary, fingerprint=fingerprint, provider="test", preset="test")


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
    def __init__(self) -> None:
        self.calls: list[str] = []

    def validate_configuration(self) -> None:
        return None

    def requires_provider_call(
        self, data: Any, *, prior_result: Any = None, force: bool = False
    ) -> bool:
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
    def __init__(self, *, failing: set[tuple[str, int]] | None = None) -> None:
        self.calls: list[tuple[str, int]] = []
        self.failing = failing or set()

    async def refresh_for_feed_item(self, feed_item_id: int) -> str:
        self.calls.append(("feed_item", feed_item_id))
        return "failed" if ("feed_item", feed_item_id) in self.failing else "created"

    async def refresh_for_cluster(self, cluster_id: int) -> str:
        self.calls.append(("cluster", cluster_id))
        return "failed" if ("cluster", cluster_id) in self.failing else "created"


class _FakeRelevanceService:
    def __init__(
        self,
        *,
        interests: list[str] | None = None,
        reused_ids: set[tuple[str, int]] | None = None,
        failing: set[tuple[str, int]] | None = None,
    ) -> None:
        self.interests = list(interests or [])
        self.reused_ids = reused_ids or set()
        self.failing = failing or set()
        self.calls: list[tuple[int, str, int]] = []

    def load_user_interests(self, user_id: int) -> list[str]:
        return list(self.interests)

    async def score_user_content_unit(
        self, user_id: int, kind: str, unit_id: int
    ) -> UserRelevanceOutcome:
        self.calls.append((user_id, kind, unit_id))
        key = (kind, unit_id)
        if key in self.failing:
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
            reused=key in self.reused_ids,
        )


def _make_factory(db_path: Path | None = None) -> sessionmaker[Session]:
    if db_path is not None:
        engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )
    else:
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
) -> int:
    with factory() as session:
        session.execute(
            text("INSERT INTO users (email, password_hash) VALUES (:e, 'hash')"),
            {"e": email},
        )
        user_id = int(session.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": email}))
        for sid in source_ids or []:
            exists = session.scalar(text("SELECT id FROM sources WHERE id = :id"), {"id": sid})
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
                    "INSERT INTO user_sources (user_id, source_id, enabled) VALUES (:uid, :sid, 1)"
                ),
                {"uid": user_id, "sid": sid},
            )
        for interest in interests or []:
            session.execute(
                text("INSERT INTO user_interests (user_id, text) VALUES (:uid, :t)"),
                {"uid": user_id, "t": interest},
            )
        session.commit()
    return user_id


def _create_manual_run(
    factory: sessionmaker[Session],
    user_id: int,
    *,
    status: str = "queued",
    reason_code: str | None = None,
    sources_total: int = 1,
    created_at: datetime | None = None,
    completed_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> int:
    ts = created_at or _utc_now()
    with factory() as session:
        row = UserManualRun(
            user_id=user_id,
            status=status,
            reason_code=reason_code,
            sources_total=sources_total,
            queued_at=ts,
            started_at=ts if status == "running" else None,
            completed_at=completed_at,
            created_at=ts,
            updated_at=updated_at or ts,
        )
        session.add(row)
        session.commit()
        return row.id


def _seed_item(
    factory: sessionmaker[Session],
    *,
    source_id: int,
    external_id: str,
    body_text: str,
    status: ProcessingStatus = ProcessingStatus.NORMALIZED,
) -> int:
    with factory() as session:
        exists = session.scalar(text("SELECT id FROM sources WHERE id = :id"), {"id": source_id})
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


def _mark_fully_analyzed(factory: sessionmaker[Session], *, kind: str, unit_id: int) -> None:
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
        assert repo.mark_relevance_dispatched(
            session,
            kind=kind,
            unit_id=unit_id,
            expected_input_fingerprint=snapshot.input_fingerprint,
            expected_summary_lineage_fingerprint=summary_lineage_fingerprint(summary),
        )
        session.commit()


def _patch_stages(
    monkeypatch: pytest.MonkeyPatch,
    *,
    collect_outcomes: list[SourceSyncResult] | None = None,
    collect_calls: list[dict[str, Any]] | None = None,
    normalize_stats: NormalizeStats | None = None,
    collect_exc: Exception | None = None,
    on_collect: Any = None,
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
        return (normalize_stats or NormalizeStats(processed=0, failed=0, skipped=0), [], 0)

    monkeypatch.setattr(manual_run, "collect_for_user", fake_collect)
    monkeypatch.setattr(manual_run, "_normalize_and_cluster", fake_normalize)


def _snapshot_onboarding_row(factory: sessionmaker[Session], user_id: int) -> dict[str, Any] | None:
    with factory() as session:
        row = session.execute(
            text("SELECT * FROM user_initial_runs WHERE user_id = :uid"),
            {"uid": user_id},
        ).mappings().one_or_none()
        return dict(row) if row is not None else None


def test_task_registered_and_beat_schedule_stays_empty() -> None:
    assert MANUAL_PIPELINE_RUN_TASK_NAME in celery_app.tasks
    assert Settings().scheduled_pipeline_enabled is False
    disabled = build_beat_schedule(Settings(scheduled_pipeline_enabled=False))
    assert "shared-pipeline" not in disabled
    assert "comments-refresh-staged" not in disabled
    assert all(entry["task"] != MANUAL_PIPELINE_RUN_TASK_NAME for entry in disabled.values())
    assert (
        build_beat_schedule(
            Settings(scheduled_pipeline_enabled=False, guest_cleanup_enabled=False)
        )
        == {}
    )
    enabled = build_beat_schedule(Settings(scheduled_pipeline_enabled=True))
    assert all(entry["task"] != MANUAL_PIPELINE_RUN_TASK_NAME for entry in enabled.values())


def test_manual_run_reuses_shared_ai_tracks_scores_updated_and_scopes_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10], interests=["postgres"])
    # 18 готовых публикаций у источника пользователя и 5 у чужого источника.
    ready_ids = []
    for idx in range(18):
        item_id = _seed_item(
            factory, source_id=10, external_id=f"shared-{idx}", body_text=f"shared {idx}"
        )
        _mark_fully_analyzed(factory, kind="feed_item", unit_id=item_id)
        ready_ids.append(item_id)
    for idx in range(5):
        _seed_item(factory, source_id=99, external_id=f"foreign-{idx}", body_text=f"foreign {idx}")

    run_id = _create_manual_run(factory, user_id, status="queued")
    collect_calls: list[dict[str, Any]] = []
    _patch_stages(
        monkeypatch,
        collect_calls=collect_calls,
        collect_outcomes=[SourceSyncResult(10, "telegram", "empty", fetched=0, saved=0)],
    )
    summarizer = _FakeSummarizer()
    importance = _FakeImportance()
    opinion = _FakeOpinionService()
    # 10 из 15 последних единиц уже имеют актуальную оценку (reused=True), 5 — пересчитаны.
    already_current = {("feed_item", item_id) for item_id in ready_ids[-10:]}
    relevance = _FakeRelevanceService(interests=["postgres"], reused_ids=already_current)
    lock = FakeRunLock()

    result = asyncio.run(
        run_manual_pipeline_run(
            user_id,
            run_id,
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
    assert result.items_collected == 0
    assert result.items_analyzed == 0
    assert result.items_reused == 15
    assert result.scores_updated == 5
    assert len(relevance.calls) == 15
    assert all(unit_id in set(ready_ids) for _uid, _kind, unit_id in relevance.calls)
    assert lock.acquired == 1 and lock.released == 1

    with factory() as session:
        row = session.get(UserManualRun, run_id)
        assert row is not None
        assert row.status == "completed"
        assert row.items_reused == 15
        assert row.scores_updated == 5


def test_manual_run_zero_interests_skips_relevance_and_excludes_current_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10], interests=[])
    item_id = _seed_item(factory, source_id=10, external_id="fresh-1", body_text="fresh")
    run_id = _create_manual_run(factory, user_id, status="queued")
    dispatched: list[tuple[str, int, list[int] | None]] = []

    monkeypatch.setattr(
        tasks.score_content_unit_for_eligible_users_task,
        "delay",
        lambda kind, uid, exclude_user_ids=None: dispatched.append((kind, uid, exclude_user_ids)),
    )
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(10, "telegram", "collected", fetched=1, saved=1)],
    )
    relevance = _FakeRelevanceService(interests=[])

    result = asyncio.run(
        run_manual_pipeline_run(
            user_id,
            run_id,
            session_factory=factory,
            settings=Settings(),
            lock=FakeRunLock(),
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=_FakeOpinionService(),  # type: ignore[arg-type]
            relevance_service=relevance,  # type: ignore[arg-type]
        )
    )

    assert result.status == "completed"
    assert result.items_analyzed == 1
    assert result.scores_updated == 0
    assert relevance.calls == []
    assert dispatched == [("feed_item", item_id, [user_id])]


def test_manual_run_no_active_sources_before_execution_marks_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[])
    run_id = _create_manual_run(factory, user_id, status="queued")
    lock = FakeRunLock()
    _patch_stages(monkeypatch)

    result = asyncio.run(
        run_manual_pipeline_run(
            user_id,
            run_id,
            session_factory=factory,
            settings=Settings(),
            lock=lock,
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
        )
    )

    assert result.status == "failed"
    assert result.reason_code == "no_active_sources"
    assert lock.acquired == 0


def test_manual_run_failure_and_warning_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _make_factory()
    lock = FakeRunLock()

    # all_sources_failed -> failed
    u1 = _seed_user(factory, email="u1@test.local", source_ids=[1, 2])
    r1 = _create_manual_run(factory, u1)
    _patch_stages(
        monkeypatch,
        collect_outcomes=[
            SourceSyncResult(1, "telegram", "failed", reason="timeout"),
            SourceSyncResult(2, "telegram", "failed", reason="timeout"),
        ],
    )
    res1 = asyncio.run(
        run_manual_pipeline_run(
            u1, r1, session_factory=factory, settings=Settings(), lock=lock
        )
    )
    assert res1.status == "failed"
    assert res1.reason_code == "all_sources_failed"

    # partial_source_failure -> completed_with_warnings
    u2 = _seed_user(factory, email="u2@test.local", source_ids=[1, 2])
    r2 = _create_manual_run(factory, u2)
    _patch_stages(
        monkeypatch,
        collect_outcomes=[
            SourceSyncResult(1, "telegram", "empty", fetched=0, saved=0),
            SourceSyncResult(2, "telegram", "failed", reason="timeout"),
        ],
    )
    res2 = asyncio.run(
        run_manual_pipeline_run(
            u2,
            r2,
            session_factory=factory,
            settings=Settings(),
            lock=lock,
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=_FakeOpinionService(),  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(),  # type: ignore[arg-type]
        )
    )
    assert res2.status == "completed_with_warnings"
    assert res2.reason_code == "partial_source_failure"

    # ai_provider_failed -> failed (все выбранные единицы упали)
    u3 = _seed_user(factory, email="u3@test.local", source_ids=[30])
    item30 = _seed_item(factory, source_id=30, external_id="ai-fail", body_text="body")
    r3 = _create_manual_run(factory, u3)
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(30, "telegram", "collected", fetched=1, saved=1)],
    )
    res3 = asyncio.run(
        run_manual_pipeline_run(
            u3,
            r3,
            session_factory=factory,
            settings=Settings(),
            lock=lock,
            summarization_service=_FakeSummarizer(failing_ids={item30}),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=_FakeOpinionService(),  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(),  # type: ignore[arg-type]
            dispatch=lambda _k, _u: None,
        )
    )
    assert res3.status == "failed"
    assert res3.reason_code == "ai_provider_failed"

    # partial_ai_failure -> completed_with_warnings
    u4 = _seed_user(factory, email="u4@test.local", source_ids=[40])
    _seed_item(factory, source_id=40, external_id="ai-ok", body_text="ok body")
    item40_fail = _seed_item(factory, source_id=40, external_id="ai-bad", body_text="bad body")
    r4 = _create_manual_run(factory, u4)
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(40, "telegram", "collected", fetched=2, saved=2)],
    )
    res4 = asyncio.run(
        run_manual_pipeline_run(
            u4,
            r4,
            session_factory=factory,
            settings=Settings(),
            lock=lock,
            summarization_service=_FakeSummarizer(failing_ids={item40_fail}),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=_FakeOpinionService(),  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(),  # type: ignore[arg-type]
            dispatch=lambda _k, _u: None,
        )
    )
    assert res4.status == "completed_with_warnings"
    assert res4.reason_code == "partial_ai_failure"

    # Мнение общества вынесено в фон: сбой opinion_service не влияет на статус completed.
    u5 = _seed_user(factory, email="u5@test.local", source_ids=[50], interests=["ai"])
    item50 = _seed_item(factory, source_id=50, external_id="enr-1", body_text="enr body")
    _mark_fully_analyzed(factory, kind="feed_item", unit_id=item50)
    r5 = _create_manual_run(factory, u5)
    _patch_stages(
        monkeypatch,
        collect_outcomes=[SourceSyncResult(50, "telegram", "empty", fetched=0, saved=0)],
    )
    enrichment_dispatched: list[tuple[str, int]] = []
    monkeypatch.setattr(
        tasks.enrich_content_unit_task,
        "delay",
        lambda kind, unit_id: enrichment_dispatched.append((kind, unit_id)),
    )
    opinion5 = _FakeOpinionService(failing={("feed_item", item50)})
    res5 = asyncio.run(
        run_manual_pipeline_run(
            u5,
            r5,
            session_factory=factory,
            settings=Settings(),
            lock=lock,
            summarization_service=_FakeSummarizer(),  # type: ignore[arg-type]
            importance_service=_FakeImportance(),  # type: ignore[arg-type]
            opinion_service=opinion5,  # type: ignore[arg-type]
            relevance_service=_FakeRelevanceService(interests=["ai"]),  # type: ignore[arg-type]
            dispatch=lambda _k, _u: None,
        )
    )
    assert res5.status == "completed"
    assert res5.reason_code is None
    assert res5.opinion_failed == 0
    assert opinion5.calls == []
    assert enrichment_dispatched == [("feed_item", item50)]

    # lock_lost -> failed (без автоповтора)
    u6 = _seed_user(factory, email="u6@test.local", source_ids=[60])
    r6 = _create_manual_run(factory, u6)
    _patch_stages(monkeypatch, collect_exc=PipelineLockLost("lost"))
    res6 = asyncio.run(
        run_manual_pipeline_run(
            u6, r6, session_factory=factory, settings=Settings(), lock=lock
        )
    )
    assert res6.status == "failed"
    assert res6.reason_code == "lock_lost"

    # internal_error -> failed
    u7 = _seed_user(factory, email="u7@test.local", source_ids=[70])
    r7 = _create_manual_run(factory, u7)
    _patch_stages(monkeypatch, collect_exc=RuntimeError("boom"))
    res7 = asyncio.run(
        run_manual_pipeline_run(
            u7, r7, session_factory=factory, settings=Settings(), lock=lock
        )
    )
    assert res7.status == "failed"
    assert res7.reason_code == "internal_error"


def test_celery_lock_busy_backoff_and_exhaustion(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10])
    run_id = _create_manual_run(factory, user_id, status="queued")
    monkeypatch.setattr(tasks, "_default_session_factory", lambda: factory)

    async def busy_run(*args, **kwargs):
        raise PipelineLockBusy("busy")

    monkeypatch.setattr(tasks, "run_manual_pipeline_run", busy_run)

    class _RetrySignal(Exception):
        def __init__(self, countdown: int, max_retries: int) -> None:
            self.countdown = countdown
            self.max_retries = max_retries

    class _FakeTask:
        def __init__(self, retries: int, task_id: str) -> None:
            self.request = SimpleNamespace(retries=retries, id=task_id)

        def retry(self, *, exc: Exception, countdown: int, max_retries: int):
            raise _RetrySignal(countdown=countdown, max_retries=max_retries)

    expected_countdowns = [15, 30, 60, 120, 120]
    for attempt, expected in enumerate(expected_countdowns):
        with pytest.raises(_RetrySignal) as exc_info:
            tasks.run_manual_pipeline_run_task.run.__func__(
                _FakeTask(attempt, f"t-{attempt}"), user_id, run_id
            )
        assert exc_info.value.countdown == expected
        assert exc_info.value.max_retries == 5

    with factory() as session:
        row = session.get(UserManualRun, run_id)
        assert row is not None
        assert row.status == "queued"
        assert row.reason_code == "waiting_for_lock"
        assert row.lock_retry_count == 5

    # Исчерпание повторов -> failed (lock_busy_exhausted).
    final = tasks.run_manual_pipeline_run_task.run.__func__(_FakeTask(5, "t-5"), user_id, run_id)
    assert final == {
        "user_id": user_id,
        "run_id": run_id,
        "status": "failed",
        "reason_code": "lock_busy_exhausted",
    }
    with factory() as session:
        row = session.get(UserManualRun, run_id)
        assert row is not None
        assert row.status == "failed"
        assert row.reason_code == "lock_busy_exhausted"


def test_worker_transition_guards_and_partial_unique_index() -> None:
    factory = _make_factory()
    u1 = _seed_user(factory, email="g1@test.local", source_ids=[10])
    u2 = _seed_user(factory, email="g2@test.local", source_ids=[10])
    r1 = _create_manual_run(factory, u1, status="queued")

    with factory() as session:
        # Чужой user_id / run_id отклоняются.
        assert record_manual_run_lock_retry(session, u2, r1) is None
        assert claim_manual_run(session, u2, r1) is False
        assert claim_manual_run(session, u1, r1 + 999) is False
        assert record_manual_run_lock_retry(session, u1, r1, task_id="task-1") == 1
        assert claim_manual_run(session, u1, r1, sources_total=1) is True
        assert touch_manual_run_heartbeat(session, u2, r1, items_collected=99) is False
        assert (
            touch_manual_run_heartbeat(session, u1, r1, items_collected=3, scores_updated=2)
            is True
        )
        assert (
            finalize_manual_run(
                session, u1, r1, status="completed", items_collected=3, scores_updated=2
            )
            is True
        )
        # Повторная финализация не перезаписывает терминальную строку.
        assert (
            finalize_manual_run(
                session, u1, r1, status="failed", reason_code="internal_error"
            )
            is False
        )
        row = session.get(UserManualRun, r1)
        assert row is not None and row.status == "completed" and row.scores_updated == 2

    # Частичный уникальный индекс блокирует две активные строки одного пользователя.
    active_1 = _create_manual_run(factory, u1, status="queued")
    assert active_1 > r1
    with pytest.raises(IntegrityError):
        _create_manual_run(factory, u1, status="running")


def test_concurrent_triggers_create_single_active_run_and_quota_slot(tmp_path: Path) -> None:
    factory = _make_factory(tmp_path / "manual_concurrent.db")
    user_id = _seed_user(factory, source_ids=[10])
    dispatched: list[tuple[int, int]] = []

    def dispatcher(uid: int, rid: int) -> str:
        dispatched.append((uid, rid))
        return f"task-{uid}-{rid}"

    def attempt(_idx: int) -> str:
        with factory() as session:
            try:
                res = trigger_manual_run(session, user_id, dispatcher=dispatcher)
                return "enqueued" if res.enqueued else "other"
            except ManualRunBlockedError as exc:
                assert exc.status_code == 409
                assert exc.payload.block_reason == "active_run"
                assert exc.payload.active_run_source == "manual"
                return "blocked"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(attempt, range(6)))

    assert outcomes.count("enqueued") == 1
    assert outcomes.count("blocked") == 5
    assert len(dispatched) == 1
    with factory() as session:
        assert session.scalar(text("SELECT COUNT(*) FROM user_manual_runs")) == 1
        status = get_manual_run_status(session, user_id)
        assert status.daily_runs_used == 1
        assert status.daily_runs_remaining == 9


def test_trigger_recovers_from_integrity_error_without_leaking_or_dispatching() -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10])
    _create_manual_run(factory, user_id, status="queued")
    dispatched: list[tuple[int, int]] = []

    with factory() as session:
        original_commit = session.commit
        first_call = {"flag": True}

        def flaky_commit() -> None:
            if first_call["flag"]:
                first_call["flag"] = False
                raise IntegrityError(
                    "INSERT INTO user_manual_runs",
                    {},
                    Exception("uq_user_manual_runs_one_active_per_user"),
                )
            original_commit()

        session.commit = flaky_commit  # type: ignore[method-assign]
        orig_snapshot = service_module._build_availability_snapshot
        calls = {"n": 0}

        def staged_snapshot(*args, **kwargs):
            calls["n"] += 1
            snap = orig_snapshot(*args, **kwargs)
            if calls["n"] == 1:
                return service_module._AvailabilitySnapshot(
                    response=snap.response.model_copy(
                        update={
                            "can_run": True,
                            "block_reason": None,
                            "active_run_source": None,
                        }
                    ),
                    retry_after_seconds=None,
                )
            return snap

        old_fn = service_module._build_availability_snapshot
        service_module._build_availability_snapshot = staged_snapshot
        try:
            with pytest.raises(ManualRunBlockedError) as exc_info:
                trigger_manual_run(
                    session,
                    user_id,
                    dispatcher=lambda uid, rid: dispatched.append((uid, rid)) or "never",
                )
        finally:
            service_module._build_availability_snapshot = old_fn

    assert exc_info.value.status_code == 409
    assert exc_info.value.payload.block_reason == "active_run"
    assert "uq_user_manual_runs" not in exc_info.value.payload.detail
    assert dispatched == []


def test_cooldown_daily_quota_utc_reset_and_precedence() -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10])
    settings = Settings(
        manual_pipeline_run_cooldown_seconds=900,
        manual_pipeline_run_daily_limit=10,
    )
    now = datetime(2026, 12, 21, 12, 0, 0)

    # completed -> 15-минутный cooldown
    _create_manual_run(
        factory,
        user_id,
        status="completed",
        created_at=now - timedelta(minutes=5),
        completed_at=now - timedelta(minutes=5),
    )
    with factory() as session:
        st = get_manual_run_status(session, user_id, settings=settings, now=now)
        assert st.can_run is False
        assert st.block_reason == "cooldown"
        assert st.cooldown_remaining_seconds == 600
        assert st.daily_runs_used == 1

    # completed_with_warnings тоже включает cooldown, а failed НЕ продлевает его.
    _create_manual_run(
        factory,
        user_id,
        status="completed_with_warnings",
        reason_code="partial_source_failure",
        created_at=now - timedelta(minutes=2),
        completed_at=now - timedelta(minutes=2),
    )
    _create_manual_run(
        factory,
        user_id,
        status="failed",
        reason_code="all_sources_failed",
        created_at=now - timedelta(seconds=30),
        completed_at=now - timedelta(seconds=30),
    )
    with factory() as session:
        st = get_manual_run_status(session, user_id, settings=settings, now=now)
        assert st.block_reason == "cooldown"
        assert st.cooldown_remaining_seconds == 780
        assert st.daily_runs_used == 3

    # Только failed (после истечения старого cooldown) -> 0s cooldown!
    after_cooldown = now + timedelta(minutes=20)
    _create_manual_run(
        factory,
        user_id,
        status="failed",
        reason_code="dispatch_failed",
        created_at=after_cooldown - timedelta(seconds=10),
        completed_at=after_cooldown - timedelta(seconds=10),
    )
    with factory() as session:
        st = get_manual_run_status(session, user_id, settings=settings, now=after_cooldown)
        assert st.can_run is True
        assert st.cooldown_remaining_seconds == 0
        assert st.daily_runs_used == 4

    # Не-skipped onboarding-запуск за этот UTC-день учитывается в квоте (4 + 1 = 5).
    with factory() as session:
        session.add(
            UserInitialRun(
                user_id=user_id,
                status="completed",
                generation=1,
                queued_at=datetime(2026, 12, 21, 1, 0, 0),
                completed_at=datetime(2026, 12, 21, 1, 2, 0),
                created_at=datetime(2026, 12, 21, 1, 0, 0),
                updated_at=datetime(2026, 12, 21, 1, 2, 0),
            )
        )
        session.commit()

    # Добиваем квоту до 10 и проверяем, что daily_limit побеждает cooldown.
    for idx in range(5):
        _create_manual_run(
            factory,
            user_id,
            status="completed",
            created_at=after_cooldown + timedelta(seconds=idx),
            completed_at=after_cooldown + timedelta(seconds=idx),
        )
    check_time = after_cooldown + timedelta(seconds=30)
    with factory() as session:
        st = get_manual_run_status(session, user_id, settings=settings, now=check_time)
        assert st.can_run is False
        assert st.block_reason == "daily_limit"
        assert st.daily_runs_used == 10
        assert st.daily_runs_remaining == 0
        assert st.daily_quota_resets_at == datetime(2026, 12, 22, 0, 0, 0, tzinfo=UTC)

    # При 0 активных источников побеждает no_active_sources даже при исчерпанной квоте.
    with factory() as session:
        session.execute(
            text("UPDATE user_sources SET enabled = 0 WHERE user_id = :uid"), {"uid": user_id}
        )
        session.commit()
        st_no_src = get_manual_run_status(session, user_id, settings=settings, now=check_time)
        assert st_no_src.block_reason == "no_active_sources"

    # В 00:00 UTC следующего дня квота одновременно сбрасывается до 0.
    next_day = datetime(2026, 12, 22, 0, 0, 0)
    with factory() as session:
        session.execute(
            text("UPDATE user_sources SET enabled = 1 WHERE user_id = :uid"), {"uid": user_id}
        )
        session.commit()
        st_reset = get_manual_run_status(session, user_id, settings=settings, now=next_day)
        assert st_reset.daily_runs_used == 0
        assert st_reset.daily_runs_remaining == 10
        assert st_reset.can_run is True


def test_onboarding_overlap_cooldown_and_strict_readonly_fr008() -> None:
    factory = _make_factory()
    u_active = _seed_user(factory, email="ob_act@test.local", source_ids=[10])
    u_stale = _seed_user(factory, email="ob_stale@test.local", source_ids=[10])
    u_done = _seed_user(factory, email="ob_done@test.local", source_ids=[10])
    now = datetime(2026, 12, 21, 15, 0, 0)

    with factory() as session:
        # Активный онбординг -> блокирует ручной запуск.
        session.add(
            UserInitialRun(
                user_id=u_active,
                status="running",
                generation=1,
                queued_at=now - timedelta(seconds=30),
                started_at=now - timedelta(seconds=20),
                created_at=now - timedelta(seconds=30),
                updated_at=now - timedelta(seconds=10),
            )
        )
        # Зависший онбординг (> 600s) -> не блокирует И НЕ МУТИРУЕТСЯ (FR-008)!
        stale_ts = now - timedelta(seconds=700)
        session.add(
            UserInitialRun(
                user_id=u_stale,
                status="running",
                generation=1,
                queued_at=stale_ts,
                started_at=stale_ts,
                created_at=stale_ts,
                updated_at=stale_ts,
            )
        )
        # Завершённый онбординг -> включает 15-минутный cooldown.
        session.add(
            UserInitialRun(
                user_id=u_done,
                status="completed",
                generation=1,
                queued_at=now - timedelta(minutes=6),
                completed_at=now - timedelta(minutes=5),
                created_at=now - timedelta(minutes=6),
                updated_at=now - timedelta(minutes=5),
            )
        )
        session.commit()

    before_stale = _snapshot_onboarding_row(factory, u_stale)
    before_active = _snapshot_onboarding_row(factory, u_active)
    before_done = _snapshot_onboarding_row(factory, u_done)

    with factory() as session:
        with pytest.raises(ManualRunBlockedError) as exc_active:
            trigger_manual_run(session, u_active, now=now)
        assert exc_active.value.status_code == 409
        assert exc_active.value.payload.block_reason == "active_run"
        assert exc_active.value.payload.active_run_source == "onboarding"

        # Зависший онбординг: GET и POST не меняют user_initial_runs!
        st_stale = get_manual_run_status(session, u_stale, now=now)
        assert st_stale.can_run is True
        res_stale = trigger_manual_run(
            session, u_stale, dispatcher=lambda u, r: f"t-{u}-{r}", now=now
        )
        assert res_stale.enqueued is True

        # Завершённый онбординг -> cooldown 10 минут (600s).
        with pytest.raises(ManualRunBlockedError) as exc_done:
            trigger_manual_run(session, u_done, now=now)
        assert exc_done.value.status_code == 429
        assert exc_done.value.payload.block_reason == "cooldown"
        assert exc_done.value.retry_after_seconds == 600

    assert _snapshot_onboarding_row(factory, u_stale) == before_stale
    assert _snapshot_onboarding_row(factory, u_active) == before_active
    assert _snapshot_onboarding_row(factory, u_done) == before_done


def test_skipped_onboarding_does_not_count_toward_daily_quota() -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10])
    now = datetime(2026, 12, 21, 10, 0, 0)
    with factory() as session:
        session.add(
            UserInitialRun(
                user_id=user_id,
                status="skipped",
                generation=1,
                reason_code="no_active_sources",
                queued_at=None,
                completed_at=now - timedelta(minutes=1),
                created_at=now - timedelta(minutes=1),
                updated_at=now - timedelta(minutes=1),
            )
        )
        session.commit()
        st = get_manual_run_status(session, user_id, now=now)
        assert st.daily_runs_used == 0
        assert st.cooldown_remaining_seconds == 0
        assert st.can_run is True


@pytest.mark.parametrize(
    ("initial_status", "age_seconds", "expected_status", "expected_reason", "expected_can_run"),
    [
        ("queued", 179, "queued", None, False),
        ("queued", 181, "failed", "stalled_timeout", True),
        ("running", 599, "running", None, False),
        ("running", 601, "failed", "stalled_timeout", True),
    ],
)
def test_lazy_staleness_timeout_on_user_manual_runs(
    initial_status: str,
    age_seconds: int,
    expected_status: str,
    expected_reason: str | None,
    expected_can_run: bool,
) -> None:
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10])
    now = datetime(2026, 12, 21, 12, 0, 0)
    stale_at = now - timedelta(seconds=age_seconds)
    _create_manual_run(
        factory,
        user_id,
        status=initial_status,
        created_at=stale_at,
        updated_at=stale_at,
    )
    with factory() as session:
        st = get_manual_run_status(session, user_id, now=now)
        assert st.last_run is not None
        assert st.last_run.status == expected_status
        assert st.last_run.reason_code == expected_reason
        assert st.can_run is expected_can_run
        assert st.cooldown_remaining_seconds == 0


def test_trigger_reacquires_user_lock_when_stale_expire_loses_race(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """При rowcount==0 и rollback в _expire_stale_active_manual_run блокировка берётся заново."""
    factory = _make_factory()
    user_id = _seed_user(factory, source_ids=[10])
    now = datetime(2026, 12, 21, 12, 0, 0)
    stale_at = now - timedelta(seconds=650)
    _create_manual_run(
        factory,
        user_id,
        status="running",
        created_at=stale_at,
        updated_at=stale_at,
    )

    events: list[str] = []
    orig_lock = service_module._lock_user
    orig_snapshot = service_module._build_availability_snapshot

    def traced_lock(session: Session, uid: int) -> None:
        events.append("lock")
        orig_lock(session, uid)

    def traced_snapshot(*args, **kwargs):
        events.append("snapshot")
        return orig_snapshot(*args, **kwargs)

    monkeypatch.setattr(service_module, "_lock_user", traced_lock)
    monkeypatch.setattr(service_module, "_build_availability_snapshot", traced_snapshot)

    with factory() as session:
        orig_execute = session.execute
        orig_rollback = session.rollback

        def intercepted_execute(statement, *args, **kwargs):
            compiled = str(statement)
            if compiled.startswith("UPDATE user_manual_runs"):
                events.append("expire_rowcount_0")
                return SimpleNamespace(rowcount=0)
            return orig_execute(statement, *args, **kwargs)

        def traced_rollback() -> None:
            events.append("rollback")
            orig_rollback()

        session.execute = intercepted_execute  # type: ignore[method-assign]
        session.rollback = traced_rollback  # type: ignore[method-assign]

        with pytest.raises(ManualRunBlockedError) as exc_info:
            trigger_manual_run(session, user_id, now=now)

    assert exc_info.value.status_code == 409
    assert exc_info.value.payload.block_reason == "active_run"
    assert events == ["lock", "expire_rowcount_0", "rollback", "lock", "snapshot", "rollback"]
