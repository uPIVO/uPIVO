"""Общий оркестратор персонального (user-scoped) прогона конвейера.

Переиспользуется однократным первичным запуском онбординга
(``onboarding_run.py``) и ручным обновлением ленты (``manual_run.py``).

Инварианты:
- ни одна транзакция БД не удерживается открытой во время сетевых/LLM-вызовов;
- сбор, нормализация/кластеризация и общий AI-этап ограничены активными
  источниками пользователя под ``PostgresAdvisoryLock``;
- все переходы состояния выполняются через переданный ``PersonalRunStateAdapter``;
- при ``PipelineLockBusy`` исключение пробрасывается вызывающей Celery-задаче;
- при ``PipelineLockLost`` и остальных сбоях фиксируется честный статус ``failed``.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.ai.importance import ImportanceService
from app.ai.service import SummarizationService
from app.core.config import get_settings
from app.db.session import get_engine
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus
from app.models.feed_item import FeedItem
from app.models.user_interest import UserInterest
from app.models.user_source import UserSource
from app.pipeline.analysis import AnalysisStats, Dispatch, run_common_analysis
from app.pipeline.lock import (
    PipelineLockBusy,
    PipelineLockLost,
    RunLock,
    ensure_lock,
    run_with_lock_watchdog,
)
from app.pipeline.run import _normalize_and_cluster, _normalize_limit, _resolve_lock
from app.processing.normalize import NormalizeStats
from app.services.collect import UserCollectResult, collect_for_user
from app.services.community_opinion import CommunityOpinionService
from app.services.user_relevance import PostgresAdvisoryLock as RelevanceAdvisoryLock
from app.services.user_relevance import (
    UserRelevanceService,
    UserRelevanceStatus,
    build_default_service,
)
from app.services.user_relevance_storage import (
    ContentUnitRef,
    InterestGuardedRepository,
    UserRelevanceCatalog,
)

logger = logging.getLogger(__name__)

_ANALYZABLE_STATUSES = (ProcessingStatus.NORMALIZED, ProcessingStatus.PROCESSED)

PersonalRunReasonCode = Literal[
    "waiting_for_lock",
    "partial_source_failure",
    "partial_ai_failure",
    "partial_enrichment_failure",
    "no_active_sources",
    "all_sources_failed",
    "ai_provider_failed",
    "lock_busy_exhausted",
    "lock_lost",
    "stalled_timeout",
    "dispatch_failed",
    "internal_error",
]

EmptySourcesStatus = Literal["skipped", "failed"]

CollectForUserFn = Callable[..., Awaitable[UserCollectResult]]
NormalizeAndClusterFn = Callable[..., tuple[NormalizeStats, Any, Any]]


@dataclass(slots=True)
class PersonalRunCounters:
    """Накопленные счётчики стадий персонального запуска."""

    sources_total: int = 0
    sources_processed: int = 0
    sources_failed: int = 0
    items_collected: int = 0
    items_analyzed: int = 0
    items_reused: int = 0
    scores_updated: int = 0
    opinion_failed: int = 0
    relevance_failed: int = 0

    def as_base_kwargs(self) -> dict[str, int]:
        """Счётчики, общие для ``user_initial_runs`` и ``user_manual_runs``."""
        return {
            "sources_total": self.sources_total,
            "sources_processed": self.sources_processed,
            "sources_failed": self.sources_failed,
            "items_collected": self.items_collected,
            "items_analyzed": self.items_analyzed,
            "items_reused": self.items_reused,
        }

    def as_manual_kwargs(self) -> dict[str, int]:
        """Счётчики для ``user_manual_runs`` (включая ``scores_updated``)."""
        return {
            **self.as_base_kwargs(),
            "scores_updated": self.scores_updated,
        }


@dataclass(frozen=True, slots=True)
class PersonalRunResult:
    """Компактный сериализуемый итог персонального прогона конвейера."""

    user_id: int
    status: str
    reason_code: PersonalRunReasonCode | None = None
    sources_total: int = 0
    sources_processed: int = 0
    sources_failed: int = 0
    items_collected: int = 0
    items_analyzed: int = 0
    items_reused: int = 0
    scores_updated: int = 0
    opinion_failed: int = 0
    relevance_failed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "status": self.status,
            "reason_code": self.reason_code,
            "sources_total": self.sources_total,
            "sources_processed": self.sources_processed,
            "sources_failed": self.sources_failed,
            "items_collected": self.items_collected,
            "items_analyzed": self.items_analyzed,
            "items_reused": self.items_reused,
            "scores_updated": self.scores_updated,
            "opinion_failed": self.opinion_failed,
            "relevance_failed": self.relevance_failed,
        }


class PersonalRunStateAdapter(Protocol):
    """Контракт коротких транзакционных переходов для конкретного типа запуска."""

    def is_queued(self, factory: sessionmaker[Session]) -> bool: ...

    def claim(
        self,
        factory: sessionmaker[Session],
        *,
        sources_total: int,
        task_id: str | None,
    ) -> bool: ...

    def touch(
        self,
        factory: sessionmaker[Session],
        counters: PersonalRunCounters,
    ) -> bool: ...

    def finalize(
        self,
        factory: sessionmaker[Session],
        *,
        status: str,
        reason_code: PersonalRunReasonCode | None,
        counters: PersonalRunCounters,
    ) -> bool: ...


async def run_personal_pipeline(
    user_id: int,
    *,
    adapter: PersonalRunStateAdapter,
    source_limit: int,
    ai_limit: int,
    enrichment_concurrency: int,
    empty_sources_status: EmptySourcesStatus = "failed",
    stale_status: str = "stale_run",
    run_label: str = "персонального запуска",
    run_context: str | None = None,
    session_factory: sessionmaker[Session] | None = None,
    lock: RunLock | None = None,
    task_id: str | None = None,
    summarization_service: SummarizationService | None = None,
    importance_service: ImportanceService | None = None,
    opinion_service: CommunityOpinionService | None = None,
    relevance_service: UserRelevanceService | None = None,
    dispatch: Dispatch | None = None,
    collect_fn: CollectForUserFn | None = None,
    normalize_fn: NormalizeAndClusterFn | None = None,
) -> PersonalRunResult:
    """Выполнить ограниченный персональный прогон для одного пользователя."""
    uses_custom_factory = session_factory is not None
    factory = session_factory if session_factory is not None else sessionmaker(bind=get_engine())
    do_collect = collect_fn if collect_fn is not None else collect_for_user
    do_normalize = normalize_fn if normalize_fn is not None else _normalize_and_cluster
    context = run_context if run_context is not None else f"user_id={user_id}"

    run_started = time.perf_counter()
    lock_acquire_ms: float | None = None
    collect_ms: float | None = None
    normalize_cluster_ms: float | None = None
    common_analysis_ms: float | None = None
    community_opinion_ms: float | None = None
    personal_relevance_ms: float | None = None
    ready_units_count = 0
    counters = PersonalRunCounters()
    outcome_status = "unknown"
    outcome_reason: str | None = None

    def _log_timing(status: str, reason_code: str | None) -> None:
        logger.info(
            "Тайминг %s: %s status=%s reason_code=%s "
            "lock_acquire_ms=%s collect_ms=%s normalize_cluster_ms=%s "
            "common_analysis_ms=%s community_opinion_ms=%s personal_relevance_ms=%s "
            "total_ms=%.1f sources_total=%s items_collected=%s items_analyzed=%s "
            "items_reused=%s ready_units=%s",
            run_label,
            context,
            status,
            reason_code or "-",
            _fmt_ms(lock_acquire_ms),
            _fmt_ms(collect_ms),
            _fmt_ms(normalize_cluster_ms),
            _fmt_ms(common_analysis_ms),
            _fmt_ms(community_opinion_ms),
            _fmt_ms(personal_relevance_ms),
            (time.perf_counter() - run_started) * 1000,
            counters.sources_total,
            counters.items_collected,
            counters.items_analyzed,
            counters.items_reused,
            ready_units_count,
        )

    def _record_result(result: PersonalRunResult) -> PersonalRunResult:
        nonlocal outcome_status, outcome_reason
        outcome_status = result.status
        outcome_reason = result.reason_code
        return result

    # Не берём общую блокировку и не запускаем сбор, если запись уже устарела.
    if not adapter.is_queued(factory):
        result = _stale_result(
            user_id, stale_status=stale_status, run_label=run_label, context=context
        )
        _log_timing(result.status, result.reason_code)
        return result

    active_source_ids = _load_active_source_ids(factory, user_id)
    if not active_source_ids:
        result = _finalize_or_stale(
            factory,
            adapter,
            user_id,
            status=empty_sources_status,
            reason_code="no_active_sources",
            counters=counters,
            stale_status=stale_status,
            run_label=run_label,
            context=context,
        )
        _log_timing(result.status, result.reason_code)
        return result

    run_lock = _resolve_lock(lock, factory)
    t_lock = time.perf_counter()
    acquired = run_lock.acquire()
    lock_acquire_ms = (time.perf_counter() - t_lock) * 1000
    if not acquired:
        logger.info("Запуск отложен (блокировка занята) [%s]: %s", run_label, context)
        _log_timing("lock_busy", "waiting_for_lock")
        raise PipelineLockBusy("skipped_locked: общий проход конвейера уже выполняется")

    counters.sources_total = len(active_source_ids)
    claimed = False
    try:
        claimed = adapter.claim(
            factory,
            sources_total=len(active_source_ids),
            task_id=task_id,
        )
        if not claimed:
            return _record_result(
                _stale_result(
                    user_id, stale_status=stale_status, run_label=run_label, context=context
                )
            )

        # Повторно проверяем активные источники после захвата блокировки.
        active_source_ids = _load_active_source_ids(factory, user_id)
        if not active_source_ids:
            counters.sources_total = 0
            return _record_result(
                _finalize_or_stale(
                    factory,
                    adapter,
                    user_id,
                    status=empty_sources_status,
                    reason_code="no_active_sources",
                    counters=counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )

        counters.sources_total = len(active_source_ids)

        # 1. Сбор публикаций только по активным источникам пользователя.
        ensure_lock(run_lock)
        t_collect = time.perf_counter()
        try:
            collected = await run_with_lock_watchdog(
                run_lock,
                do_collect(str(user_id), session_factory=factory, limit=source_limit),
            )
        finally:
            collect_ms = (time.perf_counter() - t_collect) * 1000
        if not collected.outcomes:
            counters.sources_total = 0
            return _record_result(
                _finalize_or_stale(
                    factory,
                    adapter,
                    user_id,
                    status=empty_sources_status,
                    reason_code="no_active_sources",
                    counters=counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )

        counters.sources_total = len(collected.outcomes)
        counters.sources_processed = collected.collected + collected.empty
        counters.sources_failed = collected.failed
        counters.items_collected = sum(row.saved for row in collected.outcomes)
        if not adapter.touch(factory, counters):
            return _record_result(
                _stale_result(
                    user_id,
                    counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )

        if counters.sources_total > 0 and counters.sources_failed == counters.sources_total:
            return _record_result(
                _finalize_or_stale(
                    factory,
                    adapter,
                    user_id,
                    status="failed",
                    reason_code="all_sources_failed",
                    counters=counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )

        effective_source_ids = frozenset(row.source_id for row in collected.outcomes)

        # 2. Нормализация публикаций активных источников пользователя, сущности и склейка.
        ensure_lock(run_lock)
        t_normalize = time.perf_counter()
        try:
            normalize_stats, _views, _unclustered = do_normalize(
                factory,
                limit=_normalize_limit(source_limit, counters.sources_total),
                dry_run=False,
                source_ids=effective_source_ids,
            )
        finally:
            normalize_cluster_ms = (time.perf_counter() - t_normalize) * 1000
        if not adapter.touch(factory, counters):
            return _record_result(
                _stale_result(
                    user_id,
                    counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )

        # 3. Source-scoped общий AI-этап с переиспользованием уже готовых единиц.
        pre_ready_count = len(
            _load_unit_refs(
                factory,
                effective_source_ids,
                limit=ai_limit,
                require_processed_and_importance=True,
            )
        )
        send_dispatch = dispatch if dispatch is not None else _make_other_users_dispatch(user_id)
        ensure_lock(run_lock)
        analysis_kwargs: dict[str, Any] = {
            "session_factory": factory,
            "ai_limit": ai_limit,
            "source_ids": effective_source_ids,
            "dispatch": send_dispatch,
        }
        if summarization_service is not None:
            analysis_kwargs["summarization_service"] = summarization_service
        if importance_service is not None:
            analysis_kwargs["importance_service"] = importance_service
        t_analysis = time.perf_counter()
        try:
            analysis_stats = await run_with_lock_watchdog(
                run_lock,
                run_common_analysis(**analysis_kwargs),
            )
        finally:
            common_analysis_ms = (time.perf_counter() - t_analysis) * 1000
        ensure_lock(run_lock)

        ready_units = _load_unit_refs(
            factory,
            effective_source_ids,
            limit=ai_limit,
            require_processed_and_importance=False,
        )
        ready_units_count = len(ready_units)
        counters.items_analyzed = max(0, analysis_stats.succeeded - analysis_stats.reused)
        counters.items_reused = max(
            analysis_stats.reused,
            min(pre_ready_count, max(0, ready_units_count - counters.items_analyzed)),
        )
        if not adapter.touch(factory, counters):
            return _record_result(
                _stale_result(
                    user_id,
                    counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )

        if (
            analysis_stats.selected > 0
            and analysis_stats.succeeded == 0
            and analysis_stats.failed > 0
        ):
            return _record_result(
                _finalize_or_stale(
                    factory,
                    adapter,
                    user_id,
                    status="failed",
                    reason_code="ai_provider_failed",
                    counters=counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )

        # 4. «Мнение общества» для свежих видимых единиц пользователя (до ai_limit).
        if ready_units:
            ensure_lock(run_lock)
            opinion = opinion_service or CommunityOpinionService(factory)
            t_opinion = time.perf_counter()
            try:
                counters.opinion_failed = await run_with_lock_watchdog(
                    run_lock,
                    _run_community_opinions(
                        opinion,
                        ready_units,
                        concurrency=enrichment_concurrency,
                        run_label=run_label,
                    ),
                )
            finally:
                community_opinion_ms = (time.perf_counter() - t_opinion) * 1000
            if not adapter.touch(factory, counters):
                return _record_result(
                    _stale_result(
                        user_id,
                        counters,
                        stale_status=stale_status,
                        run_label=run_label,
                        context=context,
                    )
                )

        # 5. Синхронная персональная релевантность до перевода в терминальный статус.
        if ready_units:
            ensure_lock(run_lock)
            user_interests = (
                relevance_service.load_user_interests(user_id)
                if relevance_service is not None
                else _load_user_interests(factory, user_id)
            )
            if user_interests:
                rel_service = (
                    relevance_service
                    if relevance_service is not None
                    else _build_relevance_service(factory if uses_custom_factory else None)
                )
                t_rel = time.perf_counter()
                try:
                    counters.relevance_failed, counters.scores_updated = (
                        await run_with_lock_watchdog(
                            run_lock,
                            _run_personal_relevance(
                                rel_service,
                                user_id,
                                ready_units,
                                concurrency=enrichment_concurrency,
                                run_label=run_label,
                            ),
                        )
                    )
                finally:
                    personal_relevance_ms = (time.perf_counter() - t_rel) * 1000
                ensure_lock(run_lock)

        status, reason_code = _classify_outcome(
            counters=counters,
            normalize=normalize_stats,
            analysis=analysis_stats,
        )
        return _record_result(
            _finalize_or_stale(
                factory,
                adapter,
                user_id,
                status=status,
                reason_code=reason_code,
                counters=counters,
                stale_status=stale_status,
                run_label=run_label,
                context=context,
            )
        )
    except PipelineLockBusy:
        outcome_status = "lock_busy"
        outcome_reason = "waiting_for_lock"
        raise
    except PipelineLockLost:
        logger.warning("Потеряна общая блокировка во время %s: %s", run_label, context)
        if claimed:
            return _record_result(
                _finalize_or_stale(
                    factory,
                    adapter,
                    user_id,
                    status="failed",
                    reason_code="lock_lost",
                    counters=counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )
        return _record_result(
            _stale_result(
                user_id, counters, stale_status=stale_status, run_label=run_label, context=context
            )
        )
    except Exception:
        logger.exception("Непредвиденная ошибка %s: %s", run_label, context)
        if claimed:
            return _record_result(
                _finalize_or_stale(
                    factory,
                    adapter,
                    user_id,
                    status="failed",
                    reason_code="internal_error",
                    counters=counters,
                    stale_status=stale_status,
                    run_label=run_label,
                    context=context,
                )
            )
        return _record_result(
            _stale_result(
                user_id, counters, stale_status=stale_status, run_label=run_label, context=context
            )
        )
    finally:
        _log_timing(outcome_status, outcome_reason)
        run_lock.release()


def _classify_outcome(
    *,
    counters: PersonalRunCounters,
    normalize: NormalizeStats,
    analysis: AnalysisStats,
) -> tuple[str, PersonalRunReasonCode | None]:
    """Детерминированная классификация исхода без скрытия частичных сбоев (FR-004)."""
    if 0 < counters.sources_failed < counters.sources_total:
        return "completed_with_warnings", "partial_source_failure"
    if normalize.failed > 0 or analysis.has_failures:
        return "completed_with_warnings", "partial_ai_failure"
    if counters.opinion_failed > 0 or counters.relevance_failed > 0:
        return "completed_with_warnings", "partial_enrichment_failure"
    return "completed", None


async def _run_community_opinions(
    service: CommunityOpinionService,
    units: list[ContentUnitRef],
    *,
    concurrency: int,
    run_label: str = "персонального запуска",
) -> int:
    semaphore = asyncio.Semaphore(max(1, concurrency))
    failed = 0

    async def _one(ref: ContentUnitRef) -> None:
        nonlocal failed
        async with semaphore:
            try:
                if ref.kind == "cluster":
                    outcome = await service.refresh_for_cluster(ref.unit_id)
                else:
                    outcome = await service.refresh_for_feed_item(ref.unit_id)
            except Exception as exc:
                failed += 1
                logger.warning(
                    "Ошибка «Мнения общества» во время %s: kind=%s unit_id=%s error=%s",
                    run_label,
                    ref.kind,
                    ref.unit_id,
                    type(exc).__name__,
                )
                return
            if outcome == "failed":
                failed += 1

    await asyncio.gather(*(_one(ref) for ref in units))
    return failed


async def _run_personal_relevance(
    service: UserRelevanceService,
    user_id: int,
    units: list[ContentUnitRef],
    *,
    concurrency: int,
    run_label: str = "персонального запуска",
) -> tuple[int, int]:
    """Оценить персональную релевантность и вернуть ``(relevance_failed, scores_updated)``."""
    semaphore = asyncio.Semaphore(max(1, concurrency))
    failed = 0
    scores_updated = 0

    async def _one(ref: ContentUnitRef) -> None:
        nonlocal failed, scores_updated
        async with semaphore:
            try:
                outcome = await service.score_user_content_unit(user_id, ref.kind, ref.unit_id)
            except Exception as exc:
                failed += 1
                logger.warning(
                    "Ошибка персональной оценки во время %s: "
                    "user_id=%s kind=%s unit_id=%s error=%s",
                    run_label,
                    user_id,
                    ref.kind,
                    ref.unit_id,
                    type(exc).__name__,
                )
                return
            if outcome.status is UserRelevanceStatus.FAILED:
                failed += 1
            elif outcome.status is UserRelevanceStatus.CURRENT and outcome.reused is False:
                scores_updated += 1

    await asyncio.gather(*(_one(ref) for ref in units))
    return failed, scores_updated


def _make_other_users_dispatch(excluded_user_id: int) -> Dispatch:
    """Формирует callback постановки фоновой оценки для остальных пользователей."""

    def _dispatch_others(kind: str, unit_id: int) -> Any:
        from app.workers.tasks import score_content_unit_for_eligible_users_task

        return score_content_unit_for_eligible_users_task.delay(
            kind,
            unit_id,
            exclude_user_ids=[excluded_user_id],
        )

    return _dispatch_others


def _build_relevance_service(factory: sessionmaker[Session] | None) -> UserRelevanceService:
    if factory is None:
        return build_default_service()

    from app.ai.factory import create_relevance_adapter
    from app.ai.service import RelevanceService
    from app.workers.scheduler import CeleryTaskScheduler

    bind = getattr(factory, "kw", {}).get("bind")
    engine_factory: Callable[[], Any] = (lambda: bind) if bind is not None else get_engine
    return UserRelevanceService(
        session_factory=factory,
        relevance_service_factory=lambda: RelevanceService(
            create_relevance_adapter(get_settings())
        ),
        repository=InterestGuardedRepository(),
        catalog=UserRelevanceCatalog(session_factory=factory),
        scheduler=CeleryTaskScheduler(),
        lock=RelevanceAdvisoryLock(engine_factory=engine_factory),
    )


def _load_active_source_ids(factory: sessionmaker[Session], user_id: int) -> list[int]:
    with factory() as session:
        return list(
            session.scalars(
                select(UserSource.source_id)
                .where(UserSource.user_id == user_id, UserSource.enabled.is_(True))
                .order_by(UserSource.source_id)
            ).all()
        )


def _load_user_interests(factory: sessionmaker[Session], user_id: int) -> list[str]:
    with factory() as session:
        return list(
            session.scalars(
                select(UserInterest.text)
                .where(UserInterest.user_id == user_id)
                .order_by(UserInterest.id)
            ).all()
        )


def _load_unit_refs(
    factory: sessionmaker[Session],
    source_ids: frozenset[int],
    *,
    limit: int,
    require_processed_and_importance: bool,
) -> list[ContentUnitRef]:
    if not source_ids or limit < 1:
        return []
    refs: list[ContentUnitRef] = []
    with factory() as session:
        scoped_item = aliased(FeedItem)
        scoped_link = aliased(ClusterItem)
        scoped_cluster = (
            select(scoped_link.cluster_id)
            .join(scoped_item, scoped_item.id == scoped_link.feed_item_id)
            .where(
                scoped_link.cluster_id == ContentCluster.id,
                scoped_item.source_id.in_(source_ids),
            )
        )
        allowed_statuses = (
            (ProcessingStatus.PROCESSED,)
            if require_processed_and_importance
            else _ANALYZABLE_STATUSES
        )
        cluster_stmt = (
            select(ContentCluster.id)
            .join(ClusterItem, ClusterItem.cluster_id == ContentCluster.id)
            .join(FeedItem, FeedItem.id == ClusterItem.feed_item_id)
            .where(
                scoped_cluster.exists(),
                ContentCluster.summary.is_not(None),
                ContentCluster.summary != "",
            )
        )
        if require_processed_and_importance:
            cluster_stmt = cluster_stmt.where(ContentCluster.importance_score.is_not(None))
        cluster_stmt = (
            cluster_stmt.group_by(ContentCluster.id)
            .having(
                func.count(FeedItem.id) >= 2,
                func.max(case((FeedItem.processing_status.notin_(allowed_statuses), 1), else_=0))
                == 0,
            )
            .order_by(ContentCluster.id.desc())
            .limit(limit)
        )
        for cluster_id in session.scalars(cluster_stmt).all():
            refs.append(ContentUnitRef(kind="cluster", unit_id=cluster_id))

        remaining = limit - len(refs)
        if remaining > 0:
            member_cluster = select(ClusterItem.cluster_id).where(
                ClusterItem.feed_item_id == FeedItem.id
            )
            item_stmt = select(FeedItem.id).where(
                FeedItem.source_id.in_(source_ids),
                FeedItem.processing_status.in_(allowed_statuses),
                ~member_cluster.exists(),
                FeedItem.summary.is_not(None),
                FeedItem.summary != "",
            )
            if require_processed_and_importance:
                item_stmt = item_stmt.where(FeedItem.importance_score.is_not(None))
            for item_id in session.scalars(item_stmt.order_by(FeedItem.id.desc()).limit(remaining)):
                refs.append(ContentUnitRef(kind="feed_item", unit_id=item_id))
    return refs


def _finalize_or_stale(
    factory: sessionmaker[Session],
    adapter: PersonalRunStateAdapter,
    user_id: int,
    *,
    status: str,
    reason_code: PersonalRunReasonCode | None,
    counters: PersonalRunCounters,
    stale_status: str,
    run_label: str,
    context: str,
) -> PersonalRunResult:
    updated = adapter.finalize(
        factory,
        status=status,
        reason_code=reason_code,
        counters=counters,
    )
    if not updated:
        return _stale_result(
            user_id, counters, stale_status=stale_status, run_label=run_label, context=context
        )
    return PersonalRunResult(
        user_id=user_id,
        status=status,
        reason_code=reason_code,
        **counters.as_base_kwargs(),
        scores_updated=counters.scores_updated,
        opinion_failed=counters.opinion_failed,
        relevance_failed=counters.relevance_failed,
    )


def _fmt_ms(value: float | None) -> str:
    return f"{value:.1f}" if value is not None else "-"


def _stale_result(
    user_id: int,
    counters: PersonalRunCounters | None = None,
    *,
    stale_status: str,
    run_label: str,
    context: str,
) -> PersonalRunResult:
    logger.info("Устаревший воркер %s завершён без мутаций: %s", run_label, context)
    if counters is None:
        return PersonalRunResult(user_id=user_id, status=stale_status)
    return PersonalRunResult(
        user_id=user_id,
        status=stale_status,
        **counters.as_base_kwargs(),
        scores_updated=counters.scores_updated,
        opinion_failed=counters.opinion_failed,
        relevance_failed=counters.relevance_failed,
    )
