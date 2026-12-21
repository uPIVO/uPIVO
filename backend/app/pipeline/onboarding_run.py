"""Оркестратор однократного первичного запуска контента и AI после онбординга.

Переиспользует существующие стадии конвейера (сбор, нормализацию/сущности/склейку,
source-scoped общий AI-этап, ``CommunityOpinionService`` и синхронную персональную
оценку ``UserRelevanceService``) под общей межпроцессной блокировкой
``PostgresAdvisoryLock``.

Инварианты:
- ни одна транзакция БД не удерживается открытой во время сетевых/LLM-вызовов;
- каждый переход и межстадийный heartbeat защищён фильтром ``(user_id, generation)``;
- при ``PipelineLockBusy`` исключение пробрасывается в Celery-задачу для bounded backoff;
- при ``PipelineLockLost`` и остальных сбоях состояние честно фиксируется как ``failed``
  без автоматического повтора.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.ai.importance import ImportanceService
from app.ai.service import SummarizationService
from app.core.config import Settings, get_settings
from app.db.session import get_engine
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus
from app.models.feed_item import FeedItem
from app.models.user_initial_run import UserInitialRun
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
from app.schemas.onboarding import InitialRunReasonCode
from app.services.collect import collect_for_user
from app.services.community_opinion import CommunityOpinionService
from app.services.onboarding_initial_run import (
    claim_running_generation,
    finalize_initial_run,
    touch_heartbeat,
)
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


@dataclass(frozen=True, slots=True)
class OnboardingRunResult:
    """Компактный сериализуемый итог первичного запуска онбординга."""

    user_id: int
    generation: int
    status: str
    reason_code: InitialRunReasonCode | None = None
    sources_total: int = 0
    sources_processed: int = 0
    sources_failed: int = 0
    items_collected: int = 0
    items_analyzed: int = 0
    items_reused: int = 0
    opinion_failed: int = 0
    relevance_failed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "generation": self.generation,
            "status": self.status,
            "reason_code": self.reason_code,
            "sources_total": self.sources_total,
            "sources_processed": self.sources_processed,
            "sources_failed": self.sources_failed,
            "items_collected": self.items_collected,
            "items_analyzed": self.items_analyzed,
            "items_reused": self.items_reused,
            "opinion_failed": self.opinion_failed,
            "relevance_failed": self.relevance_failed,
        }


@dataclass(slots=True)
class _RunCounters:
    sources_total: int = 0
    sources_processed: int = 0
    sources_failed: int = 0
    items_collected: int = 0
    items_analyzed: int = 0
    items_reused: int = 0
    opinion_failed: int = 0
    relevance_failed: int = 0

    def as_kwargs(self) -> dict[str, int]:
        return {
            "sources_total": self.sources_total,
            "sources_processed": self.sources_processed,
            "sources_failed": self.sources_failed,
            "items_collected": self.items_collected,
            "items_analyzed": self.items_analyzed,
            "items_reused": self.items_reused,
        }


async def run_onboarding_initial_run(
    user_id: int,
    generation: int,
    *,
    session_factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
    lock: RunLock | None = None,
    task_id: str | None = None,
    summarization_service: SummarizationService | None = None,
    importance_service: ImportanceService | None = None,
    opinion_service: CommunityOpinionService | None = None,
    relevance_service: UserRelevanceService | None = None,
    dispatch: Dispatch | None = None,
) -> OnboardingRunResult:
    """Выполнить ограниченный первичный прогон для одного пользователя и поколения."""
    conf = settings or get_settings()
    uses_custom_factory = session_factory is not None
    factory = session_factory if session_factory is not None else sessionmaker(bind=get_engine())
    source_limit = conf.onboarding_initial_run_source_limit
    ai_limit = conf.onboarding_initial_run_ai_limit
    enrichment_concurrency = conf.onboarding_initial_run_enrichment_concurrency

    # Не берём общую блокировку и не запускаем сбор, если поколение уже устарело.
    if not _is_queued_generation(factory, user_id, generation):
        return _stale_result(user_id, generation)

    active_source_ids = _load_active_source_ids(factory, user_id)
    if not active_source_ids:
        return _finalize_or_stale(
            factory,
            user_id,
            generation,
            status="skipped",
            reason_code="no_active_sources",
            counters=_RunCounters(sources_total=0),
        )

    run_lock = _resolve_lock(lock, factory)
    if not run_lock.acquire():
        logger.info(
            "Первичный запуск отложен (блокировка занята): user_id=%s generation=%s",
            user_id,
            generation,
        )
        raise PipelineLockBusy("skipped_locked: общий проход конвейера уже выполняется")

    counters = _RunCounters(sources_total=len(active_source_ids))
    claimed = False
    try:
        claimed = _claim_generation(
            factory,
            user_id,
            generation,
            sources_total=len(active_source_ids),
            task_id=task_id,
        )
        if not claimed:
            return _stale_result(user_id, generation)

        # Повторно проверяем активные источники после захвата блокировки.
        active_source_ids = _load_active_source_ids(factory, user_id)
        if not active_source_ids:
            counters.sources_total = 0
            return _finalize_or_stale(
                factory,
                user_id,
                generation,
                status="skipped",
                reason_code="no_active_sources",
                counters=counters,
            )

        counters.sources_total = len(active_source_ids)

        # 1. Сбор публикаций только по активным источникам пользователя (лимит 5/источник).
        ensure_lock(run_lock)
        collected = await run_with_lock_watchdog(
            run_lock,
            collect_for_user(str(user_id), session_factory=factory, limit=source_limit),
        )
        if not collected.outcomes:
            counters.sources_total = 0
            return _finalize_or_stale(
                factory,
                user_id,
                generation,
                status="skipped",
                reason_code="no_active_sources",
                counters=counters,
            )

        counters.sources_total = len(collected.outcomes)
        counters.sources_processed = collected.collected + collected.empty
        counters.sources_failed = collected.failed
        counters.items_collected = sum(row.saved for row in collected.outcomes)
        if not _touch(factory, user_id, generation, counters):
            return _stale_result(user_id, generation, counters)

        if counters.sources_total > 0 and counters.sources_failed == counters.sources_total:
            return _finalize_or_stale(
                factory,
                user_id,
                generation,
                status="failed",
                reason_code="all_sources_failed",
                counters=counters,
            )

        effective_source_ids = frozenset(row.source_id for row in collected.outcomes)

        # 2. Нормализация публикаций активных источников пользователя, сущности и кластеризация.
        ensure_lock(run_lock)
        normalize_stats, _views, _unclustered = _normalize_and_cluster(
            factory,
            limit=_normalize_limit(source_limit, counters.sources_total),
            dry_run=False,
            source_ids=effective_source_ids,
        )
        if not _touch(factory, user_id, generation, counters):
            return _stale_result(user_id, generation, counters)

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
        analysis_stats = await run_with_lock_watchdog(
            run_lock,
            run_common_analysis(**analysis_kwargs),
        )
        ensure_lock(run_lock)

        ready_units = _load_unit_refs(
            factory,
            effective_source_ids,
            limit=ai_limit,
            require_processed_and_importance=False,
        )
        counters.items_analyzed = max(0, analysis_stats.succeeded - analysis_stats.reused)
        counters.items_reused = max(
            analysis_stats.reused,
            min(pre_ready_count, max(0, len(ready_units) - counters.items_analyzed)),
        )
        if not _touch(factory, user_id, generation, counters):
            return _stale_result(user_id, generation, counters)

        if (
            analysis_stats.selected > 0
            and analysis_stats.succeeded == 0
            and analysis_stats.failed > 0
        ):
            return _finalize_or_stale(
                factory,
                user_id,
                generation,
                status="failed",
                reason_code="ai_provider_failed",
                counters=counters,
            )

        # 4. «Мнение общества» для свежих видимых единиц пользователя (до ai_limit).
        if ready_units:
            ensure_lock(run_lock)
            opinion = opinion_service or CommunityOpinionService(factory)
            counters.opinion_failed = await run_with_lock_watchdog(
                run_lock,
                _run_community_opinions(
                    opinion,
                    ready_units,
                    concurrency=enrichment_concurrency,
                ),
            )
            if not _touch(factory, user_id, generation, counters):
                return _stale_result(user_id, generation, counters)

        # 5. Синхронная персональная релевантность до перевода в completed.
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
                counters.relevance_failed = await run_with_lock_watchdog(
                    run_lock,
                    _run_personal_relevance(
                        rel_service,
                        user_id,
                        ready_units,
                        concurrency=enrichment_concurrency,
                    ),
                )
                ensure_lock(run_lock)

        status, reason_code = _classify_outcome(
            counters=counters,
            normalize=normalize_stats,
            analysis=analysis_stats,
        )
        return _finalize_or_stale(
            factory,
            user_id,
            generation,
            status=status,
            reason_code=reason_code,
            counters=counters,
        )
    except PipelineLockBusy:
        raise
    except PipelineLockLost:
        logger.warning(
            "Первичный запуск потерял общую блокировку: user_id=%s generation=%s",
            user_id,
            generation,
        )
        if claimed:
            return _finalize_or_stale(
                factory,
                user_id,
                generation,
                status="failed",
                reason_code="lock_lost",
                counters=counters,
            )
        return _stale_result(user_id, generation, counters)
    except Exception:
        logger.exception(
            "Непредвиденная ошибка первичного запуска: user_id=%s generation=%s",
            user_id,
            generation,
        )
        if claimed:
            return _finalize_or_stale(
                factory,
                user_id,
                generation,
                status="failed",
                reason_code="internal_error",
                counters=counters,
            )
        return _stale_result(user_id, generation, counters)
    finally:
        run_lock.release()


def _classify_outcome(
    *,
    counters: _RunCounters,
    normalize: NormalizeStats,
    analysis: AnalysisStats,
) -> tuple[str, InitialRunReasonCode | None]:
    """Детерминированная классификация исхода без скрытия частичных сбоев."""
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
                    "Ошибка «Мнения общества» в первичном запуске: kind=%s unit_id=%s error=%s",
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
) -> int:
    semaphore = asyncio.Semaphore(max(1, concurrency))
    failed = 0

    async def _one(ref: ContentUnitRef) -> None:
        nonlocal failed
        async with semaphore:
            try:
                outcome = await service.score_user_content_unit(user_id, ref.kind, ref.unit_id)
            except Exception as exc:
                failed += 1
                logger.warning(
                    "Ошибка персональной оценки в первичном запуске: "
                    "user_id=%s kind=%s unit_id=%s error=%s",
                    user_id,
                    ref.kind,
                    ref.unit_id,
                    type(exc).__name__,
                )
                return
            if outcome.status is UserRelevanceStatus.FAILED:
                failed += 1

    await asyncio.gather(*(_one(ref) for ref in units))
    return failed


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


def _is_queued_generation(
    factory: sessionmaker[Session],
    user_id: int,
    generation: int,
) -> bool:
    with factory() as session:
        row = session.execute(
            select(UserInitialRun.generation, UserInitialRun.status).where(
                UserInitialRun.user_id == user_id
            )
        ).one_or_none()
    if row is None:
        return False
    row_generation, row_status = row
    return row_generation == generation and row_status == "queued"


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


def _claim_generation(
    factory: sessionmaker[Session],
    user_id: int,
    generation: int,
    *,
    sources_total: int,
    task_id: str | None,
) -> bool:
    with factory() as session:
        return claim_running_generation(
            session,
            user_id,
            generation,
            sources_total=sources_total,
            task_id=task_id,
        )


def _touch(
    factory: sessionmaker[Session],
    user_id: int,
    generation: int,
    counters: _RunCounters,
) -> bool:
    with factory() as session:
        return touch_heartbeat(session, user_id, generation, **counters.as_kwargs())


def _finalize_or_stale(
    factory: sessionmaker[Session],
    user_id: int,
    generation: int,
    *,
    status: str,
    reason_code: InitialRunReasonCode | None,
    counters: _RunCounters,
) -> OnboardingRunResult:
    with factory() as session:
        updated = finalize_initial_run(
            session,
            user_id,
            generation,
            status=status,  # type: ignore[arg-type]
            reason_code=reason_code,
            **counters.as_kwargs(),
        )
    if not updated:
        return _stale_result(user_id, generation, counters)
    return OnboardingRunResult(
        user_id=user_id,
        generation=generation,
        status=status,
        reason_code=reason_code,
        **counters.as_kwargs(),
        opinion_failed=counters.opinion_failed,
        relevance_failed=counters.relevance_failed,
    )


def _stale_result(
    user_id: int,
    generation: int,
    counters: _RunCounters | None = None,
) -> OnboardingRunResult:
    logger.info(
        "Устаревший воркер первичного запуска завершён без мутаций: user_id=%s generation=%s",
        user_id,
        generation,
    )
    if counters is None:
        return OnboardingRunResult(
            user_id=user_id,
            generation=generation,
            status="stale_generation",
        )
    return OnboardingRunResult(
        user_id=user_id,
        generation=generation,
        status="stale_generation",
        **counters.as_kwargs(),
        opinion_failed=counters.opinion_failed,
        relevance_failed=counters.relevance_failed,
    )
