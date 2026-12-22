"""Потоковый оркестратор персонального (user-scoped) прогона конвейера.

Переиспользуется однократным первичным запуском онбординга
(``onboarding_run.py``) и ручным обновлением ленты (``manual_run.py``).

Инварианты:
- ни одна транзакция БД не удерживается открытой во время сетевых/LLM-вызовов;
- источники опрашиваются параллельно в text-only режиме без медиа и комментариев;
- нормализация и кластеризация сериализуются ``normalize_cluster_lock``;
- квота AI-единиц распределяется честно через ``SourceQuotaAllocator``;
- Community Opinion вынесен из критического пути (передаётся через хук
  ``on_unit_ready`` для фонового обогащения B5-BE);
- публикация событий Redis Pub/Sub (``card_ready``/``run_status``) работает по
  принципу best-effort и никогда не роняет прогон;
- все переходы состояния выполняются через ``PersonalRunStateAdapter`` под
  ``PostgresAdvisoryLock`` с защитой ``generation`` / ``status``.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Collection
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.ai.importance import ImportanceService
from app.ai.service import RelevanceService, SummarizationService
from app.clustering.persist import cluster_feed
from app.core.config import get_settings
from app.core.redis import (
    publish_event_async,
    set_enrichment_status_async,
    user_events_channel,
)
from app.db.session import get_engine
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus
from app.models.feed_item import FeedItem
from app.models.source import Source
from app.models.user_interest import UserInterest
from app.models.user_source import UserSource
from app.pipeline.analysis import (
    Dispatch,
    UnitKind,
    analyze_single_unit_streaming,
)
from app.pipeline.lock import (
    PipelineLockBusy,
    PipelineLockLost,
    RunLock,
    ensure_lock,
    run_with_lock_watchdog,
)
from app.pipeline.run import (
    _collect_source_unit_candidates,
    _normalize_and_cluster,
    _resolve_lock,
    mark_units_processing,
    normalize_and_cluster_source_batch,
    revert_overflow_units_to_pending,
    revert_processing_items_to_pending,
)
from app.processing.normalize import NormalizeStats
from app.services.collect import UserCollectResult, collect_for_user
from app.services.community_opinion import CommunityOpinionService
from app.services.source_sync import sync_sources_parallel_text_only
from app.services.user_relevance import UserRelevanceService
from app.services.user_relevance_storage import ContentUnitRef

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
# Хук для B5-BE (постановка фоновой задачи enrichment.enrich_content_unit).
OnUnitReadyHook = Callable[[UnitKind, int], Any]


class SourceQuotaAllocator:
    """Честное распределение лимита AI-единиц между активными источниками запуска.

    Для N активных источников каждый получает базовую квоту ``floor(ai_limit / N)``,
    а остаток попадает в ``shared_overflow_pool``. Неиспользованные слоты пустых или
    упавших источников переводятся в общий пул и перераспределяются ожидающим
    overflow-кандидатам других источников. Сумма выданных слотов никогда не превышает
    ``ai_limit``.
    """

    def __init__(self, source_ids: Collection[int], ai_limit: int) -> None:
        if ai_limit < 0:
            raise ValueError("ai_limit must be >= 0")
        unique_ids = sorted(set(source_ids))
        self._ai_limit = ai_limit
        self._sources = set(unique_ids)
        count = len(unique_ids)
        self.base_quota = ai_limit // count if count > 0 else 0
        self.shared_overflow_pool = ai_limit - (self.base_quota * count) if count > 0 else ai_limit
        self._remaining_base: dict[int, int] = {sid: self.base_quota for sid in unique_ids}
        self._completed: set[int] = set()
        self._granted = 0

    @property
    def total_granted(self) -> int:
        return self._granted

    @property
    def remaining_total(self) -> int:
        return max(0, self._ai_limit - self._granted)

    def remaining_base(self, source_id: int) -> int:
        return self._remaining_base.get(source_id, 0)

    def _can_draw_overflow(self) -> bool:
        return self.base_quota == 0

    def claim(self, source_id: int, candidates_count: int) -> int:
        """Зарезервировать до ``candidates_count`` слотов для ``source_id``."""
        if source_id not in self._sources or candidates_count < 0:
            return 0
        base_rem = self._remaining_base[source_id]
        from_base = min(candidates_count, base_rem)
        self._remaining_base[source_id] = base_rem - from_base
        self._granted += from_base
        shortfall = candidates_count - from_base
        from_overflow = 0
        if shortfall > 0 and self.shared_overflow_pool > 0 and self._can_draw_overflow():
            from_overflow = min(
                shortfall,
                self.shared_overflow_pool,
                self._ai_limit - self._granted,
            )
            self.shared_overflow_pool -= from_overflow
            self._granted += from_overflow
        return from_base + from_overflow

    def drain_overflow(self, requested: int) -> int:
        """Выдать слоты из ``shared_overflow_pool`` отложенным overflow-кандидатам."""
        if requested <= 0 or self.shared_overflow_pool <= 0:
            return 0
        granted = min(requested, self.shared_overflow_pool, self._ai_limit - self._granted)
        if granted > 0:
            self.shared_overflow_pool -= granted
            self._granted += granted
        return granted

    def mark_failed(self, source_id: int) -> int:
        """Освободить неиспользованную базовую квоту упавшего источника в общий пул."""
        return self.release_source(source_id)

    def release_source(self, source_id: int) -> int:
        """Отметить источник завершённым и перевести остаток его базы в общий пул."""
        if source_id not in self._sources or source_id in self._completed:
            return 0
        self._completed.add(source_id)
        unused = self._remaining_base.get(source_id, 0)
        self._remaining_base[source_id] = 0
        self.shared_overflow_pool += unused
        return unused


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
    run_kind: Literal["onboarding", "manual"] | None = None,
    run_id: int | None = None,
    generation: int | None = None,
    session_factory: sessionmaker[Session] | None = None,
    lock: RunLock | None = None,
    task_id: str | None = None,
    summarization_service: SummarizationService | None = None,
    importance_service: ImportanceService | None = None,
    opinion_service: CommunityOpinionService | None = None,  # noqa: ARG001 - вынесен в фон (B5-BE)
    relevance_service: UserRelevanceService | None = None,
    direct_relevance_service: RelevanceService | None = None,
    dispatch: Dispatch | None = None,
    collect_fn: CollectForUserFn | None = None,
    normalize_fn: NormalizeAndClusterFn | None = None,
    on_unit_ready: OnUnitReadyHook | None = None,
) -> PersonalRunResult:
    """Выполнить потоковый персональный прогон для одного пользователя.

    ``opinion_service`` оставлен в сигнатуре только для обратной совместимости:
    синхронное ожидание «Мнения общества» отвязано от финализации запуска и
    перенесено в фоновую задачу, подключаемую через хук ``on_unit_ready``.
    """
    factory = session_factory if session_factory is not None else sessionmaker(bind=get_engine())
    context = run_context if run_context is not None else f"user_id={user_id}"
    resolved_run_kind, resolved_run_id, resolved_generation = _resolve_event_identity(
        adapter, run_kind=run_kind, run_id=run_id, generation=generation
    )
    settings = get_settings()

    run_started = time.perf_counter()
    lock_acquire_ms: float | None = None
    collect_ms: float | None = None
    normalize_cluster_ms = 0.0
    common_analysis_ms = 0.0
    community_opinion_ms: float | None = None
    personal_relevance_ms: float | None = None
    first_card_ready_ms: float | None = None
    ready_units_count = 0
    background_enrichment_dispatched = 0
    normalize_failed = 0
    ai_selected = 0
    ai_failed = 0
    counters = PersonalRunCounters()
    outcome_status = "unknown"
    outcome_reason: str | None = None

    def _log_timing(status: str, reason_code: str | None) -> None:
        logger.info(
            "Тайминг %s: %s status=%s reason_code=%s "
            "lock_acquire_ms=%s collect_ms=%s normalize_cluster_ms=%s "
            "common_analysis_ms=%s community_opinion_ms=%s personal_relevance_ms=%s "
            "first_card_ready_ms=%s total_ms=%.1f sources_total=%s items_collected=%s "
            "items_analyzed=%s items_reused=%s ready_units=%s background_enrichment_dispatched=%s",
            run_label,
            context,
            status,
            reason_code or "-",
            _fmt_ms(lock_acquire_ms),
            _fmt_ms(collect_ms),
            _fmt_ms(normalize_cluster_ms if normalize_cluster_ms > 0 else None),
            _fmt_ms(common_analysis_ms if common_analysis_ms > 0 else None),
            _fmt_ms(community_opinion_ms),
            _fmt_ms(personal_relevance_ms),
            _fmt_ms(first_card_ready_ms),
            (time.perf_counter() - run_started) * 1000,
            counters.sources_total,
            counters.items_collected,
            counters.items_analyzed,
            counters.items_reused,
            ready_units_count,
            background_enrichment_dispatched,
        )

    def _record_result(result: PersonalRunResult) -> PersonalRunResult:
        nonlocal outcome_status, outcome_reason
        outcome_status = result.status
        outcome_reason = result.reason_code
        return result

    async def _publish_run_status(status: str, reason_code: str | None) -> None:
        await publish_event_async(
            user_events_channel(user_id),
            "run_status",
            _build_run_status_payload(
                run_kind=resolved_run_kind,
                run_id=resolved_run_id,
                generation=resolved_generation,
                status=status,
                reason_code=reason_code,
                counters=counters,
            ),
        )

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
        if result.status != stale_status:
            await _publish_run_status(result.status, result.reason_code)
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
            if result.status != stale_status:
                await _publish_run_status(result.status, result.reason_code)
            return _record_result(result)

        counters.sources_total = len(active_source_ids)
        ensure_lock(run_lock)

        user_interests = (
            relevance_service.load_user_interests(user_id)
            if relevance_service is not None
            else _load_user_interests(factory, user_id)
        )
        send_dispatch = dispatch if dispatch is not None else _make_other_users_dispatch(user_id)
        unit_ready_hook = (
            on_unit_ready if on_unit_ready is not None else _make_enrichment_dispatch()
        )
        use_custom_collect = collect_fn is not None and collect_fn is not collect_for_user
        use_custom_normalize = (
            normalize_fn is not None and normalize_fn is not _normalize_and_cluster
        )

        async def _execute_streaming() -> PersonalRunResult:
            nonlocal collect_ms, normalize_cluster_ms, common_analysis_ms
            nonlocal first_card_ready_ms, ready_units_count, background_enrichment_dispatched
            nonlocal normalize_failed, ai_selected, ai_failed

            async with AsyncExitStack() as stack:
                sum_service = await _prepare_summarization_service(
                    stack, settings, summarization_service
                )
                imp_service = await _prepare_importance_service(
                    stack, settings, importance_service
                )
                rel_direct = await _prepare_direct_relevance_service(
                    stack,
                    settings,
                    direct_relevance_service=direct_relevance_service,
                    user_relevance_service=relevance_service,
                    has_interests=bool(user_interests),
                )

                allocator = SourceQuotaAllocator(active_source_ids, ai_limit)
                normalize_cluster_lock = asyncio.Lock()
                queue: asyncio.Queue[tuple[UnitKind, int] | None] = asyncio.Queue()
                queued_or_seen: set[tuple[UnitKind, int]] = set()
                deferred_overflow: deque[tuple[int, UnitKind, int]] = deque()
                deferred_duplicate_item_ids: set[int] = set()
                claimed_item_ids: set[int] = set()
                stale_flag = False
                worker_count = max(1, enrichment_concurrency)

                def _protected_cluster_ids() -> frozenset[int]:
                    return frozenset(
                        unit_id for _sid, kind, unit_id in deferred_overflow if kind == "cluster"
                    )

                def _enqueue_units(units: Collection[tuple[UnitKind, int]]) -> None:
                    nonlocal ai_selected
                    for ref in units:
                        queued_or_seen.add(ref)
                        ai_selected += 1
                        queue.put_nowait(ref)

                def _drain_deferred() -> None:
                    if not deferred_overflow or allocator.shared_overflow_pool <= 0:
                        return
                    granted = allocator.drain_overflow(len(deferred_overflow))
                    if granted <= 0:
                        return
                    promoted: list[tuple[UnitKind, int]] = []
                    for _ in range(granted):
                        if not deferred_overflow:
                            break
                        _sid, kind, unit_id = deferred_overflow.popleft()
                        if (kind, unit_id) not in queued_or_seen:
                            promoted.append((kind, unit_id))
                    if promoted:
                        with factory() as session:
                            claimed_item_ids.update(mark_units_processing(session, promoted))
                            session.commit()
                        _enqueue_units(promoted)

                async def _worker() -> None:
                    nonlocal common_analysis_ms, first_card_ready_ms, ready_units_count
                    nonlocal background_enrichment_dispatched, ai_failed, stale_flag
                    while not stale_flag:
                        item = await queue.get()
                        try:
                            if item is None or stale_flag:
                                return
                            kind, unit_id = item
                            t_ai = time.perf_counter()
                            res = await analyze_single_unit_streaming(
                                session_factory=factory,
                                kind=kind,
                                unit_id=unit_id,
                                summarization_service=sum_service,
                                importance_service=imp_service,
                                user_id=user_id,
                                user_interests=user_interests,
                                relevance_service=rel_direct,
                                user_relevance_service=relevance_service,
                                relevance_timeout_seconds=settings.personal_relevance_timeout_seconds,
                            )
                            common_analysis_ms += (time.perf_counter() - t_ai) * 1000
                            if stale_flag:
                                return

                            if res.status in ("succeeded", "reused"):
                                ready_units_count += 1
                                if res.reused:
                                    counters.items_reused += 1
                                else:
                                    counters.items_analyzed += 1
                                if res.score_updated:
                                    counters.scores_updated += 1
                                if res.relevance_failed:
                                    counters.relevance_failed += 1
                                if res.needs_dispatch:
                                    try:
                                        send_dispatch(kind, unit_id)
                                    except Exception:
                                        ai_failed += 1
                                        logger.warning(
                                            "Не удалось поставить фоновую оценку для остальных "
                                            "пользователей: kind=%s unit_id=%s",
                                            kind,
                                            unit_id,
                                        )
                                if not adapter.touch(factory, counters):
                                    stale_flag = True
                                    return
                                payload = _build_card_ready_payload(
                                    factory,
                                    kind=kind,
                                    unit_id=unit_id,
                                    run_kind=resolved_run_kind,
                                    run_id=resolved_run_id,
                                    generation=resolved_generation,
                                    counters=counters,
                                )
                                if payload is not None:
                                    await publish_event_async(
                                        user_events_channel(user_id), "card_ready", payload
                                    )
                                if first_card_ready_ms is None:
                                    first_card_ready_ms = (
                                        time.perf_counter() - run_started
                                    ) * 1000
                                # Фоновое обогащение запускаем только при наличии публикаций
                                # без синхронизации комментариев (избегаем лишнего pending).
                                if _unit_needs_enrichment(factory, kind=kind, unit_id=unit_id):
                                    try:
                                        hook_result = unit_ready_hook(kind, unit_id)
                                        if inspect.isawaitable(hook_result):
                                            await hook_result
                                        background_enrichment_dispatched += 1
                                    except Exception:
                                        logger.warning(
                                            "Ошибка хука фонового обогащения: kind=%s unit_id=%s",
                                            kind,
                                            unit_id,
                                            exc_info=True,
                                        )
                            else:
                                ai_failed += 1
                                if not adapter.touch(factory, counters):
                                    stale_flag = True
                                    return
                        finally:
                            queue.task_done()

                workers = [asyncio.create_task(_worker()) for _ in range(worker_count)]
                t_collect = time.perf_counter()
                try:
                    async def _iter_outcomes():
                        nonlocal allocator
                        if use_custom_collect:
                            assert collect_fn is not None
                            collected = await collect_fn(
                                str(user_id), session_factory=factory, limit=source_limit
                            )
                            counters.sources_total = len(collected.outcomes)
                            if not collected.outcomes:
                                return
                            allocator = SourceQuotaAllocator(
                                [row.source_id for row in collected.outcomes], ai_limit
                            )
                            for row in collected.outcomes:
                                yield row
                        else:
                            async for row in sync_sources_parallel_text_only(
                                active_source_ids,
                                session_factory=factory,
                                limit=source_limit,
                            ):
                                yield row

                    async for row in _iter_outcomes():
                        if stale_flag:
                            break
                        counters.items_collected += row.saved
                        if row.status == "failed":
                            counters.sources_failed += 1
                            allocator.mark_failed(row.source_id)
                        else:
                            counters.sources_processed += 1
                            async with normalize_cluster_lock:
                                t_norm = time.perf_counter()
                                try:
                                    if use_custom_normalize:
                                        assert normalize_fn is not None
                                        norm_stats, _views, _unclustered = await asyncio.to_thread(
                                            normalize_fn,
                                            factory,
                                            limit=source_limit,
                                            dry_run=False,
                                            source_ids=frozenset((row.source_id,)),
                                        )
                                        normalize_failed += norm_stats.failed
                                        with factory() as session:
                                            candidates = _collect_source_unit_candidates(
                                                session, source_id=row.source_id
                                            )
                                        newly_norm_ids: tuple[int, ...] = ()
                                    else:
                                        protected_ids = _protected_cluster_ids()
                                        batch = await asyncio.to_thread(
                                            normalize_and_cluster_source_batch,
                                            factory,
                                            source_id=row.source_id,
                                            limit=source_limit,
                                            protected_cluster_ids=protected_ids,
                                        )
                                        normalize_failed += batch.normalize.failed
                                        candidates = list(batch.units)
                                        newly_norm_ids = batch.newly_normalized_ids
                                        deferred_duplicate_item_ids.update(
                                            batch.deferred_duplicate_item_ids
                                        )
                                finally:
                                    normalize_cluster_ms += (time.perf_counter() - t_norm) * 1000

                                new_units = [ref for ref in candidates if ref not in queued_or_seen]
                                allowed = allocator.claim(row.source_id, len(new_units))
                                selected_units = new_units[:allowed]
                                overflow_units = new_units[allowed:]
                                if selected_units or (overflow_units and newly_norm_ids):
                                    with factory() as session:
                                        if selected_units:
                                            claimed_item_ids.update(
                                                mark_units_processing(session, selected_units)
                                            )
                                        if overflow_units and newly_norm_ids:
                                            revert_overflow_units_to_pending(
                                                session,
                                                overflow_units,
                                                eligible_item_ids=newly_norm_ids,
                                            )
                                        session.commit()
                                _enqueue_units(selected_units)
                                for kind, unit_id in overflow_units:
                                    deferred_overflow.append((row.source_id, kind, unit_id))
                            allocator.release_source(row.source_id)

                        async with normalize_cluster_lock:
                            _drain_deferred()

                        if not adapter.touch(factory, counters):
                            stale_flag = True
                            break
                        await _publish_run_status("running", None)

                    collect_ms = (time.perf_counter() - t_collect) * 1000

                    if not stale_flag and counters.sources_total == 0:
                        for task in workers:
                            task.cancel()
                        await asyncio.gather(*workers, return_exceptions=True)
                        res_empty = _finalize_or_stale(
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
                        if res_empty.status != stale_status:
                            await _publish_run_status(res_empty.status, res_empty.reason_code)
                        return res_empty

                    if not stale_flag:
                        async with normalize_cluster_lock:
                            _drain_deferred()
                        for _ in workers:
                            queue.put_nowait(None)
                        await asyncio.gather(*workers)
                        if not stale_flag and deferred_duplicate_item_ids:
                            async with normalize_cluster_lock:
                                _reconcile_deferred_duplicates(
                                    factory,
                                    deferred_duplicate_item_ids,
                                    protected_cluster_ids=_protected_cluster_ids(),
                                )
                    else:
                        for task in workers:
                            task.cancel()
                        await asyncio.gather(*workers, return_exceptions=True)
                except BaseException:
                    for task in workers:
                        task.cancel()
                    await asyncio.gather(*workers, return_exceptions=True)
                    raise
                finally:
                    if claimed_item_ids:
                        _cleanup_stranded_processing(factory, claimed_item_ids)

                if stale_flag:
                    return _stale_result(
                        user_id,
                        counters,
                        stale_status=stale_status,
                        run_label=run_label,
                        context=context,
                    )

                if counters.sources_total > 0 and counters.sources_failed == counters.sources_total:
                    final = _finalize_or_stale(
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
                elif ai_selected > 0 and ready_units_count == 0 and ai_failed > 0:
                    final = _finalize_or_stale(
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
                else:
                    status, reason_code = _classify_streaming_outcome(
                        counters=counters,
                        normalize_failed=normalize_failed,
                        ai_failed=ai_failed,
                    )
                    final = _finalize_or_stale(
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
                if final.status != stale_status:
                    await _publish_run_status(final.status, final.reason_code)
                return final

        return _record_result(await run_with_lock_watchdog(run_lock, _execute_streaming()))
    except PipelineLockBusy:
        outcome_status = "lock_busy"
        outcome_reason = "waiting_for_lock"
        raise
    except PipelineLockLost:
        logger.warning("Потеряна общая блокировка во время %s: %s", run_label, context)
        if claimed:
            final_lost = _finalize_or_stale(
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
            if final_lost.status != stale_status:
                await _publish_run_status(final_lost.status, final_lost.reason_code)
            return _record_result(final_lost)
        return _record_result(
            _stale_result(
                user_id, counters, stale_status=stale_status, run_label=run_label, context=context
            )
        )
    except Exception:
        logger.exception("Непредвиденная ошибка %s: %s", run_label, context)
        if claimed:
            final_err = _finalize_or_stale(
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
            if final_err.status != stale_status:
                await _publish_run_status(final_err.status, final_err.reason_code)
            return _record_result(final_err)
        return _record_result(
            _stale_result(
                user_id, counters, stale_status=stale_status, run_label=run_label, context=context
            )
        )
    finally:
        _log_timing(outcome_status, outcome_reason)
        run_lock.release()


def _classify_streaming_outcome(
    *,
    counters: PersonalRunCounters,
    normalize_failed: int,
    ai_failed: int,
) -> tuple[str, PersonalRunReasonCode | None]:
    """Детерминированная классификация исхода потокового запуска без скрытия сбоев."""
    if 0 < counters.sources_failed < counters.sources_total:
        return "completed_with_warnings", "partial_source_failure"
    if normalize_failed > 0 or ai_failed > 0:
        return "completed_with_warnings", "partial_ai_failure"
    if counters.opinion_failed > 0 or counters.relevance_failed > 0:
        return "completed_with_warnings", "partial_enrichment_failure"
    return "completed", None


def _resolve_event_identity(
    adapter: PersonalRunStateAdapter,
    *,
    run_kind: Literal["onboarding", "manual"] | None,
    run_id: int | None,
    generation: int | None,
) -> tuple[Literal["onboarding", "manual"], int | None, int | None]:
    adapter_gen = getattr(adapter, "_generation", None)
    adapter_run_id = getattr(adapter, "_run_id", None)
    resolved_kind: Literal["onboarding", "manual"]
    if run_kind is not None:
        resolved_kind = run_kind
    elif adapter_run_id is not None:
        resolved_kind = "manual"
    else:
        resolved_kind = "onboarding"
    return (
        resolved_kind,
        run_id if run_id is not None else adapter_run_id,
        generation if generation is not None else adapter_gen,
    )


def _build_run_status_payload(
    *,
    run_kind: Literal["onboarding", "manual"],
    run_id: int | None,
    generation: int | None,
    status: str,
    reason_code: str | None,
    counters: PersonalRunCounters,
) -> dict[str, Any]:
    return {
        "run_kind": run_kind,
        "run_id": run_id,
        "generation": generation,
        "status": status,
        "is_active": status in ("queued", "running"),
        "reason_code": reason_code,
        **counters.as_base_kwargs(),
    }


def _build_card_ready_payload(
    factory: sessionmaker[Session],
    *,
    kind: UnitKind,
    unit_id: int,
    run_kind: Literal["onboarding", "manual"],
    run_id: int | None,
    generation: int | None,
    counters: PersonalRunCounters,
) -> dict[str, Any] | None:
    """Собрать JSON-полезную нагрузку события ``card_ready`` по контракту SSE."""
    with factory() as session:
        if kind == "cluster":
            cluster = session.get(ContentCluster, unit_id)
            if cluster is None or not cluster.summary:
                return None
            rows = session.execute(
                select(FeedItem, Source, ClusterItem.is_primary)
                .join(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
                .join(Source, Source.id == FeedItem.source_id)
                .where(ClusterItem.cluster_id == unit_id)
                .order_by(ClusterItem.is_primary.desc(), FeedItem.id.asc())
            ).all()
            if not rows:
                return None
            primary_item, primary_source, _is_primary = rows[0]
            seen_src: set[int] = set()
            related_sources = []
            for _item, src, _flag in rows:
                if src.id in seen_src:
                    continue
                seen_src.add(src.id)
                related_sources.append(
                    {"id": src.id, "name": src.name, "type": _source_type_str(src.type)}
                )
            card = {
                "id": primary_item.id,
                "title": cluster.title or primary_item.title or "",
                "summary": cluster.summary,
                "author": primary_item.author,
                "published_at": _fmt_iso_utc(primary_item.published_at),
                "source": {
                    "id": primary_source.id,
                    "name": primary_source.name,
                    "type": _source_type_str(primary_source.type),
                },
                "original_url": primary_item.original_url,
                "is_cluster": True,
                "cluster_id": cluster.id,
                "items_count": len(rows),
                "related_sources": related_sources,
                "preview_image": None,
            }
        else:
            row = session.execute(
                select(FeedItem, Source)
                .join(Source, Source.id == FeedItem.source_id)
                .where(FeedItem.id == unit_id)
            ).one_or_none()
            if row is None:
                return None
            item, src = row
            if not item.summary:
                return None
            src_payload = {"id": src.id, "name": src.name, "type": _source_type_str(src.type)}
            card = {
                "id": item.id,
                "title": item.title or "",
                "summary": item.summary,
                "author": item.author,
                "published_at": _fmt_iso_utc(item.published_at),
                "source": src_payload,
                "original_url": item.original_url,
                "is_cluster": False,
                "cluster_id": None,
                "items_count": 1,
                "related_sources": [src_payload],
                "preview_image": None,
            }

    return {
        "run_kind": run_kind,
        "run_id": run_id,
        "generation": generation,
        "card": card,
        "progress": counters.as_base_kwargs(),
    }


def _source_type_str(source_type: Any) -> str:
    return source_type.value if hasattr(source_type, "value") else str(source_type)


def _fmt_iso_utc(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        text = value.isoformat()
        if text.endswith("+00:00"):
            return text.replace("+00:00", "Z")
        return text if text.endswith("Z") else f"{text}Z"
    return str(value)


async def _enter_adapter_if_supported(stack: AsyncExitStack, service: Any) -> None:
    adapter = getattr(service, "_adapter", None)
    if adapter is not None and hasattr(adapter, "__aenter__") and hasattr(adapter, "__aexit__"):
        await stack.enter_async_context(adapter)


async def _prepare_summarization_service(
    stack: AsyncExitStack,
    settings: Any,
    provided: SummarizationService | None,
) -> SummarizationService:
    if provided is not None:
        await _enter_adapter_if_supported(stack, provided)
        return provided
    from app.ai.factory import create_summary_adapter

    adapter = create_summary_adapter(settings)
    if hasattr(adapter, "__aenter__") and hasattr(adapter, "__aexit__"):
        adapter = await stack.enter_async_context(adapter)
    return SummarizationService(adapter)


async def _prepare_importance_service(
    stack: AsyncExitStack,
    settings: Any,
    provided: ImportanceService | None,
) -> ImportanceService:
    if provided is not None:
        await _enter_adapter_if_supported(stack, provided)
        return provided
    from app.ai.factory import create_importance_adapter

    adapter = create_importance_adapter(settings)
    if hasattr(adapter, "__aenter__") and hasattr(adapter, "__aexit__"):
        adapter = await stack.enter_async_context(adapter)
    return ImportanceService(adapter)


async def _prepare_direct_relevance_service(
    stack: AsyncExitStack,
    settings: Any,
    *,
    direct_relevance_service: RelevanceService | None,
    user_relevance_service: UserRelevanceService | None,
    has_interests: bool,
) -> RelevanceService | None:
    if direct_relevance_service is not None:
        await _enter_adapter_if_supported(stack, direct_relevance_service)
        return direct_relevance_service
    if user_relevance_service is not None or not has_interests:
        return None
    from app.ai.factory import create_relevance_adapter

    adapter = create_relevance_adapter(settings)
    if hasattr(adapter, "__aenter__") and hasattr(adapter, "__aexit__"):
        adapter = await stack.enter_async_context(adapter)
    return RelevanceService(adapter)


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


def _unit_needs_enrichment(
    factory: sessionmaker[Session],
    *,
    kind: UnitKind,
    unit_id: int,
) -> bool:
    """Проверяет, есть ли у единицы публикации без синхронизации комментариев."""
    with factory() as session:
        if kind == "cluster":
            stmt = (
                select(FeedItem.id)
                .join(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
                .where(
                    ClusterItem.cluster_id == unit_id,
                    FeedItem.last_comments_synced_at.is_(None),
                )
                .limit(1)
            )
        else:
            stmt = (
                select(FeedItem.id)
                .where(
                    FeedItem.id == unit_id,
                    FeedItem.last_comments_synced_at.is_(None),
                )
                .limit(1)
            )
        return session.scalar(stmt) is not None


def _reconcile_deferred_duplicates(
    factory: sessionmaker[Session],
    item_ids: Collection[int],
    *,
    protected_cluster_ids: Collection[int] = (),
) -> None:
    """Докрепляет отложенные дубли к уже завершённым кластерам без новых карточек."""
    ids = sorted(set(item_ids))
    if not ids:
        return
    with factory() as session:
        pending_rows = session.scalars(
            select(FeedItem)
            .where(
                FeedItem.id.in_(ids),
                FeedItem.processing_status == ProcessingStatus.PENDING,
                FeedItem.summary.is_(None),
            )
            .order_by(FeedItem.id)
        ).all()
        if not pending_rows:
            return
        protected_set = set(protected_cluster_ids)
        existing_cluster_ids = set(session.scalars(select(ContentCluster.id)).all())
        reopened_ids = [row.id for row in pending_rows]
        reopened_set = set(reopened_ids)
        for row in pending_rows:
            row.processing_status = ProcessingStatus.NORMALIZED
        session.flush()
        cluster_feed(session, write=True, protected_cluster_ids=protected_cluster_ids)
        # Если связанный воркер завершился с ошибкой/откатом, отложенные дубли могли
        # остаться без кластера или склеиться друг с другом в новый несуммаризированный
        # кластер. Такие кластеры расформировываем, а публикации возвращаем в PENDING.
        candidate_clusters = session.scalars(
            select(ContentCluster)
            .join(ClusterItem, ClusterItem.cluster_id == ContentCluster.id)
            .where(
                ClusterItem.feed_item_id.in_(reopened_ids),
                ContentCluster.summary.is_(None),
            )
            .distinct()
        ).all()
        dissolved_cluster_ids: list[int] = []
        for cluster in candidate_clusters:
            if cluster.id in existing_cluster_ids or cluster.id in protected_set:
                continue
            member_ids = set(
                session.scalars(
                    select(ClusterItem.feed_item_id).where(
                        ClusterItem.cluster_id == cluster.id
                    )
                ).all()
            )
            if member_ids and member_ids.issubset(reopened_set):
                dissolved_cluster_ids.append(cluster.id)
        if dissolved_cluster_ids:
            session.execute(
                delete(ClusterItem).where(
                    ClusterItem.cluster_id.in_(dissolved_cluster_ids)
                )
            )
            session.execute(
                delete(ContentCluster).where(
                    ContentCluster.id.in_(dissolved_cluster_ids)
                )
            )
            session.flush()

        member_cluster = select(ClusterItem.cluster_id).where(
            ClusterItem.feed_item_id == FeedItem.id
        )
        unlinked = session.scalars(
            select(FeedItem)
            .where(
                FeedItem.id.in_(reopened_ids),
                FeedItem.processing_status == ProcessingStatus.NORMALIZED,
                FeedItem.summary.is_(None),
                ~member_cluster.exists(),
            )
            .order_by(FeedItem.id)
        ).all()
        for row in unlinked:
            row.processing_status = ProcessingStatus.PENDING
        session.commit()


def _cleanup_stranded_processing(
    factory: sessionmaker[Session],
    item_ids: Collection[int],
) -> None:
    """Возвращает оставшиеся в ``PROCESSING`` публикации этого запуска в ``PENDING``."""
    try:
        with factory() as session:
            reverted = revert_processing_items_to_pending(session, item_ids)
            if reverted:
                logger.warning(
                    "Откачены застрявшие в PROCESSING публикации после остановки прогона: %s",
                    reverted,
                )
            session.commit()
    except Exception:
        logger.warning(
            "Не удалось откатить застрявшие PROCESSING-публикации", exc_info=True
        )


def _make_enrichment_dispatch() -> OnUnitReadyHook:
    """Формирует default-хук постановки фонового обогащения готовой карточки."""

    async def _dispatch_enrichment(kind: UnitKind, unit_id: int) -> Any:
        from app.workers.tasks import enrich_content_unit_task

        # Сначала записываем pending в Redis, чтобы воркер не опередил статус.
        await set_enrichment_status_async(
            kind,
            unit_id,
            media="pending",
            opinion="pending",
        )
        try:
            return enrich_content_unit_task.delay(kind, unit_id)
        except Exception:
            await set_enrichment_status_async(
                kind,
                unit_id,
                media="idle",
                opinion="idle",
            )
            raise

    return _dispatch_enrichment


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
