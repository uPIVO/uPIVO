"""Регрессионные тесты инвариантов 006/008/009 для потокового конвейера (010, T030)."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.analysis_metadata import summary_lineage_fingerprint
from app.ai.dto import ImportanceResult, RelevanceInput, RelevanceResult, SummaryResult
from app.ai.importance import IMPORTANCE_AGGREGATION_VERSION, IMPORTANCE_WEIGHTS
from app.ai.repository import ContentUnitAnalysisRepository, SaveDisposition
from app.api import feed as feed_api
from app.core.config import Settings
from app.core.redis import set_async_redis_client_override
from app.models.enums import ProcessingStatus, SourceType
from app.models.feed_item import FeedItem
from app.models.source import Source
from app.models.user import User
from app.models.user_initial_run import UserInitialRun
from app.models.user_item_score import UserItemScore
from app.models.user_manual_run import UserManualRun
from app.models.user_source import UserSource
from app.pipeline.onboarding_run import _OnboardingRunStateAdapter
from app.pipeline.personal_run import run_personal_pipeline
from app.pipeline.run import _extract_entities
from app.schemas.onboarding import resolve_initial_run_message
from app.schemas.pipeline import resolve_manual_run_message
from app.services.collect import UserCollectResult
from app.services.manual_pipeline_run import ManualRunBlockedError, trigger_manual_run
from app.services.onboarding_initial_run import complete_onboarding
from app.services.source_sync import SourceSyncResult
from tests.fake_run_lock import FakeRunLock
from tests.test_streaming_personal_run import _SCHEMA_SQL


def _make_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        for statement in _SCHEMA_SQL:
            conn.execute(text(statement))
    return sessionmaker(bind=engine, expire_on_commit=False)


class _RecordingRedis:
    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []
        self.state: dict[str, dict[str, str]] = {}

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        return 1

    async def hset(self, key: str, mapping: dict[str, str]) -> int:
        self.state.setdefault(key, {}).update(mapping)
        return len(mapping)

    async def expire(self, _key: str, _ttl: int) -> bool:
        return True


class _ForbidSummarizer:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def requires_provider_call(self, *_args: Any, **_kwargs: Any) -> bool:
        return False

    async def summarize(self, *_args: Any, **_kwargs: Any) -> Any:
        self.calls.append("summarize")
        raise AssertionError("Платный вызов summarize не должен происходить при reuse")


class _ForbidImportance:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def requires_provider_call(self, *_args: Any, **_kwargs: Any) -> bool:
        return False

    async def score_importance(self, *_args: Any, **_kwargs: Any) -> Any:
        self.calls.append("importance")
        raise AssertionError("Платный вызов importance не должен происходить при reuse")


class _FakeDirectRelevance:
    def __init__(self) -> None:
        self.calls: list[RelevanceInput] = []

    async def score_relevance(self, data: RelevanceInput) -> RelevanceResult:
        self.calls.append(data)
        return RelevanceResult(
            score=0.82,
            model="jev-fake",
            prompt_version="content-relevance-noul-v1",
            reason="match",
        )


def _seed_user(
    factory: sessionmaker[Session],
    *,
    email: str | None = "reg@example.com",
    is_guest: bool = False,
    guest_client_key_hash: str | None = None,
    source_ids: tuple[int, ...] = (1,),
    with_initial_run: bool = False,
) -> int:
    now = datetime.now(UTC).replace(tzinfo=None)
    with factory() as session:
        user = User(
            email=email,
            password_hash=None if is_guest else "hashed",
            is_guest=is_guest,
            guest_client_key_hash=guest_client_key_hash,
            created_at=now,
        )
        session.add(user)
        session.flush()
        for sid in source_ids:
            if session.get(Source, sid) is None:
                session.add(
                    Source(
                        id=sid,
                        type=SourceType.TELEGRAM,
                        name=f"Source {sid}",
                        canonical_url=f"https://t.me/s{sid}",
                        external_id=f"s{sid}",
                    )
                )
            session.add(UserSource(user_id=user.id, source_id=sid, enabled=True))
        if with_initial_run:
            session.add(
                UserInitialRun(
                    user_id=user.id,
                    status="queued",
                    generation=1,
                    queued_at=now,
                )
            )
        session.commit()
        return user.id


def _seed_processed_item(
    factory: sessionmaker[Session],
    *,
    source_id: int,
    external_id: str,
) -> int:
    now = datetime.now(UTC).replace(tzinfo=None)
    repo = ContentUnitAnalysisRepository()
    with factory() as session:
        item = FeedItem(
            source_id=source_id,
            external_id=external_id,
            title="Готовая новость",
            body_text="Полный текст публикации для переиспользования.",
            original_url=f"https://t.me/s{source_id}/{external_id}",
            published_at=now,
            processing_status=ProcessingStatus.NORMALIZED,
            content_hash=f"hash-{source_id}-{external_id}",
        )
        session.add(item)
        session.flush()
        _extract_entities(session, source_ids=(source_id,))
        item_id = item.id
        snapshot = repo.load_snapshot(session, kind="feed_item", unit_id=item_id)
        assert snapshot is not None
        summary = SummaryResult(
            summary="Краткая выжимка уже готовой карточки из общего каталога.",
            fingerprint=f"v1:{hashlib.sha256(f'{source_id}:{external_id}'.encode()).hexdigest()}",
            provider="test",
            preset="test",
        )
        importance = ImportanceResult(
            scale_score=2.0,
            significance_score=1.0,
            reaction_score=0.5,
            total_score=3.5,
            weights=IMPORTANCE_WEIGHTS,
            aggregation_version=IMPORTANCE_AGGREGATION_VERSION,
            fingerprint=f"v1:{hashlib.sha256(f'imp:{summary.summary}'.encode()).hexdigest()}",
            provider="test",
            model="test",
        )
        assert (
            repo.save_summary(
                session,
                kind="feed_item",
                unit_id=item_id,
                expected_input_fingerprint=snapshot.input_fingerprint,
                result=summary,
            )
            is SaveDisposition.CURRENT
        )
        assert (
            repo.save_importance(
                session,
                kind="feed_item",
                unit_id=item_id,
                expected_input_fingerprint=snapshot.input_fingerprint,
                expected_summary_lineage_fingerprint=summary_lineage_fingerprint(summary),
                result=importance,
            )
            is SaveDisposition.CURRENT
        )
        assert repo.mark_unit_processed(
            session,
            kind="feed_item",
            unit_id=item_id,
            expected_input_fingerprint=snapshot.input_fingerprint,
            expected_summary=summary,
            expected_importance=importance,
        )
        session.commit()
        return item_id


def test_default_settings_preserve_scheduled_and_manual_run_guardrails() -> None:
    """SCHEDULED_PIPELINE_ENABLED выключен по умолчанию, лимиты 009 сохранены."""
    settings = Settings(_env_file=None)
    assert settings.scheduled_pipeline_enabled is False
    assert settings.manual_pipeline_run_cooldown_seconds == 900
    assert settings.manual_pipeline_run_daily_limit == 10
    assert settings.manual_pipeline_run_source_limit == 5
    assert settings.manual_pipeline_run_ai_limit == 15
    assert settings.onboarding_initial_run_source_limit == 5
    assert settings.onboarding_initial_run_ai_limit == 15


def test_feed_router_is_strictly_read_only() -> None:
    """Все маршруты /api/feed* допускают только GET/HEAD без побочных мутаций."""
    assert feed_api.router.routes
    for route in feed_api.router.routes:
        methods = getattr(route, "methods", set())
        assert methods <= {"GET", "HEAD"}, f"Неожиданный HTTP-метод {methods} на {route.path}"


def test_onboarding_initial_run_guard_is_one_time() -> None:
    """Повторный вызов complete_onboarding не создаёт новое поколение и не ставит задачу."""
    factory = _make_factory()
    user_id = _seed_user(factory, email="once@example.com", source_ids=(10,))
    dispatched: list[tuple[int, int]] = []

    def _dispatcher(uid: int, gen: int) -> str:
        dispatched.append((uid, gen))
        return f"task-{uid}-{gen}"

    with factory() as session:
        first = complete_onboarding(
            session,
            user_id,
            settings=Settings(_env_file=None),
            dispatcher=_dispatcher,
        )
    assert first.enqueued is True
    assert first.response.generation == 1
    assert dispatched == [(user_id, 1)]

    with factory() as session:
        second = complete_onboarding(
            session,
            user_id,
            settings=Settings(_env_file=None),
            dispatcher=_dispatcher,
        )
    assert second.enqueued is False
    assert second.response.generation == 1
    assert dispatched == [(user_id, 1)]


def test_manual_run_enforces_cooldown_and_daily_quota() -> None:
    """009: cooldown 15 минут после completed и суточный лимит 10 попыток за день UTC."""
    factory = _make_factory()
    user_id = _seed_user(factory, email="quota@example.com", source_ids=(20,))
    settings = Settings(_env_file=None)
    now = datetime.now(UTC).replace(tzinfo=None)

    # 1) Cooldown после completed ручного запуска в пределах 15 минут.
    with factory() as session:
        session.add(
            UserManualRun(
                user_id=user_id,
                status="completed",
                queued_at=now - timedelta(minutes=2),
                completed_at=now - timedelta(minutes=1),
            )
        )
        session.commit()

    with factory() as session, pytest.raises(ManualRunBlockedError) as exc_cd:
        trigger_manual_run(
            session,
            user_id,
            settings=settings,
            dispatcher=lambda _u, _r: "should-not-run",
        )
    assert exc_cd.value.status_code == 429
    assert exc_cd.value.payload.block_reason == "cooldown"

    # 2) После 10 попыток (включая failed) за текущий день UTC срабатывает daily_limit.
    with factory() as session:
        for idx in range(9):
            session.add(
                UserManualRun(
                    user_id=user_id,
                    status="failed",
                    reason_code="internal_error",
                    queued_at=now - timedelta(minutes=30 + idx),
                    completed_at=now - timedelta(minutes=29 + idx),
                )
            )
        session.commit()

    with factory() as session, pytest.raises(ManualRunBlockedError) as exc_quota:
        trigger_manual_run(
            session,
            user_id,
            settings=settings,
            dispatcher=lambda _u, _r: "should-not-run",
        )
    assert exc_quota.value.status_code == 429
    assert exc_quota.value.payload.block_reason == "daily_limit"


def test_streaming_pipeline_reuses_shared_catalog_with_zero_paid_ai_and_isolates_guests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """008+010: общий каталог переиспользуется без summarize/importance, гости изолированы."""
    factory = _make_factory()
    guest_a = _seed_user(
        factory,
        email=None,
        is_guest=True,
        guest_client_key_hash="a" * 64,
        source_ids=(30,),
        with_initial_run=True,
    )
    guest_b = _seed_user(
        factory,
        email=None,
        is_guest=True,
        guest_client_key_hash="b" * 64,
        source_ids=(31,),
        with_initial_run=True,
    )
    item_id = _seed_processed_item(factory, source_id=30, external_id="shared-1")

    redis = _RecordingRedis()
    set_async_redis_client_override(redis)  # type: ignore[arg-type]
    try:
        async def _fake_collect(identifier: str, *, session_factory=None, limit=None):
            return UserCollectResult(
                user_id=int(identifier),
                email=None,
                outcomes=[SourceSyncResult(30, "telegram", "collected", fetched=1, saved=1)],
            )

        summarizer = _ForbidSummarizer()
        importance = _ForbidImportance()
        relevance = _FakeDirectRelevance()
        hooks: list[tuple[str, int]] = []

        result = asyncio.run(
            run_personal_pipeline(
                guest_a,
                adapter=_OnboardingRunStateAdapter(guest_a, 1),
                source_limit=5,
                ai_limit=15,
                enrichment_concurrency=2,
                session_factory=factory,
                lock=FakeRunLock(),
                summarization_service=summarizer,  # type: ignore[arg-type]
                importance_service=importance,  # type: ignore[arg-type]
                direct_relevance_service=relevance,  # type: ignore[arg-type]
                collect_fn=_fake_collect,
                dispatch=lambda _k, _u: None,
                on_unit_ready=lambda kind, unit_id: hooks.append((kind, unit_id)),
            )
        )
    finally:
        set_async_redis_client_override(None)

    assert result.status == "completed"
    assert result.items_analyzed == 0
    assert result.items_reused == 1
    assert summarizer.calls == []
    assert importance.calls == []
    assert hooks == [("feed_item", item_id)]

    # События SSE опубликованы только в канал guest_a, но не guest_b.
    assert any(ch == f"upivo:events:user:{guest_a}" for ch, _ in redis.published)
    assert not any(ch == f"upivo:events:user:{guest_b}" for ch, _ in redis.published)

    # Строка UserInitialRun guest_b не затронута.
    with factory() as session:
        run_b = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == guest_b))
        assert run_b is not None
        assert run_b.status == "queued"
        scores_b = session.scalars(
            select(UserItemScore).where(UserItemScore.user_id == guest_b)
        ).all()
        assert scores_b == []


def test_partial_and_all_source_failures_return_russian_messages() -> None:
    """Частичный и полный сбой источников дают честные русские статусные сообщения."""
    factory = _make_factory()

    # Частичный сбой источников: 1 собран (пусто), 1 упал -> completed_with_warnings.
    uid_partial = _seed_user(
        factory, email="partial@example.com", source_ids=(40, 41), with_initial_run=True
    )

    async def _collect_partial(identifier: str, *, session_factory=None, limit=None):
        return UserCollectResult(
            user_id=int(identifier),
            email="partial@example.com",
            outcomes=[
                SourceSyncResult(40, "telegram", "empty", fetched=0, saved=0),
                SourceSyncResult(41, "telegram", "failed", reason="timeout"),
            ],
        )

    res_partial = asyncio.run(
        run_personal_pipeline(
            uid_partial,
            adapter=_OnboardingRunStateAdapter(uid_partial, 1),
            source_limit=5,
            ai_limit=15,
            enrichment_concurrency=2,
            session_factory=factory,
            lock=FakeRunLock(),
            summarization_service=_ForbidSummarizer(),  # type: ignore[arg-type]
            importance_service=_ForbidImportance(),  # type: ignore[arg-type]
            collect_fn=_collect_partial,
            dispatch=lambda _k, _u: None,
            on_unit_ready=lambda _k, _u: None,
        )
    )
    assert res_partial.status == "completed_with_warnings"
    assert res_partial.reason_code == "partial_source_failure"
    msg_init_partial = resolve_initial_run_message(
        res_partial.status, res_partial.reason_code  # type: ignore[arg-type]
    )
    msg_man_partial = resolve_manual_run_message(
        res_partial.status, res_partial.reason_code  # type: ignore[arg-type]
    )
    assert "часть источников" in msg_init_partial.lower()
    assert "часть источников" in msg_man_partial.lower()

    # Полный сбой всех источников -> failed / all_sources_failed.
    uid_all = _seed_user(
        factory, email="allfail@example.com", source_ids=(50, 51), with_initial_run=True
    )

    async def _collect_all_failed(identifier: str, *, session_factory=None, limit=None):
        return UserCollectResult(
            user_id=int(identifier),
            email="allfail@example.com",
            outcomes=[
                SourceSyncResult(50, "telegram", "failed", reason="timeout"),
                SourceSyncResult(51, "telegram", "failed", reason="dns"),
            ],
        )

    res_all = asyncio.run(
        run_personal_pipeline(
            uid_all,
            adapter=_OnboardingRunStateAdapter(uid_all, 1),
            source_limit=5,
            ai_limit=15,
            enrichment_concurrency=2,
            session_factory=factory,
            lock=FakeRunLock(),
            summarization_service=_ForbidSummarizer(),  # type: ignore[arg-type]
            importance_service=_ForbidImportance(),  # type: ignore[arg-type]
            collect_fn=_collect_all_failed,
            dispatch=lambda _k, _u: None,
            on_unit_ready=lambda _k, _u: None,
        )
    )
    assert res_all.status == "failed"
    assert res_all.reason_code == "all_sources_failed"
    msg_init_all = resolve_initial_run_message(
        res_all.status, res_all.reason_code  # type: ignore[arg-type]
    )
    msg_man_all = resolve_manual_run_message(
        res_all.status, res_all.reason_code  # type: ignore[arg-type]
    )
    assert "ни из одного" in msg_init_all.lower()
    assert "ни из одного" in msg_man_all.lower()
