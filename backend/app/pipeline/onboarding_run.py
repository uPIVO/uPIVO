"""Тонкая обёртка однократного первичного запуска контента и AI после онбординга.

Делегирует выполнение общему user-scoped оркестратору
``app.pipeline.personal_run.run_personal_pipeline`` с сохранением контракта
``run_onboarding_initial_run`` и ``OnboardingRunResult``.

Инварианты:
- ни одна транзакция БД не удерживается открытой во время сетевых/LLM-вызовов;
- каждый переход и межстадийный heartbeat защищён фильтром ``(user_id, generation)``;
- при ``PipelineLockBusy`` исключение пробрасывается в Celery-задачу для bounded backoff;
- при ``PipelineLockLost`` и остальных сбоях состояние честно фиксируется как ``failed``
  без автоматического повтора.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.importance import ImportanceService
from app.ai.service import SummarizationService
from app.core.config import Settings, get_settings
from app.models.enums import ProcessingStatus
from app.models.user_initial_run import UserInitialRun
from app.pipeline.analysis import Dispatch
from app.pipeline.lock import RunLock
from app.pipeline.personal_run import (
    PersonalRunCounters,
    PersonalRunReasonCode,
    run_personal_pipeline,
)
from app.pipeline.run import _normalize_and_cluster
from app.schemas.onboarding import InitialRunReasonCode
from app.services.collect import collect_for_user
from app.services.community_opinion import CommunityOpinionService
from app.services.onboarding_initial_run import (
    claim_running_generation,
    finalize_initial_run,
    touch_heartbeat,
)
from app.services.user_relevance import UserRelevanceService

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


class _OnboardingRunStateAdapter:
    """Адаптер переходов ``user_initial_runs`` с защитой ``(user_id, generation)``."""

    def __init__(self, user_id: int, generation: int) -> None:
        self._user_id = user_id
        self._generation = generation

    def is_queued(self, factory: sessionmaker[Session]) -> bool:
        with factory() as session:
            row = session.execute(
                select(UserInitialRun.generation, UserInitialRun.status).where(
                    UserInitialRun.user_id == self._user_id
                )
            ).one_or_none()
        if row is None:
            return False
        row_generation, row_status = row
        return row_generation == self._generation and row_status == "queued"

    def claim(
        self,
        factory: sessionmaker[Session],
        *,
        sources_total: int,
        task_id: str | None,
    ) -> bool:
        with factory() as session:
            return claim_running_generation(
                session,
                self._user_id,
                self._generation,
                sources_total=sources_total,
                task_id=task_id,
            )

    def touch(
        self,
        factory: sessionmaker[Session],
        counters: PersonalRunCounters,
    ) -> bool:
        with factory() as session:
            return touch_heartbeat(
                session,
                self._user_id,
                self._generation,
                **counters.as_base_kwargs(),
            )

    def finalize(
        self,
        factory: sessionmaker[Session],
        *,
        status: str,
        reason_code: PersonalRunReasonCode | None,
        counters: PersonalRunCounters,
    ) -> bool:
        with factory() as session:
            return finalize_initial_run(
                session,
                self._user_id,
                self._generation,
                status=status,  # type: ignore[arg-type]
                reason_code=reason_code,
                **counters.as_base_kwargs(),
            )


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
    result = await run_personal_pipeline(
        user_id,
        adapter=_OnboardingRunStateAdapter(user_id, generation),
        source_limit=conf.onboarding_initial_run_source_limit,
        ai_limit=conf.onboarding_initial_run_ai_limit,
        enrichment_concurrency=conf.onboarding_initial_run_enrichment_concurrency,
        empty_sources_status="skipped",
        stale_status="stale_generation",
        run_label="первичного запуска",
        run_context=f"user_id={user_id} generation={generation}",
        session_factory=session_factory,
        lock=lock,
        task_id=task_id,
        summarization_service=summarization_service,
        importance_service=importance_service,
        opinion_service=opinion_service,
        relevance_service=relevance_service,
        dispatch=dispatch,
        collect_fn=collect_for_user,
        normalize_fn=_normalize_and_cluster,
    )
    return OnboardingRunResult(
        user_id=result.user_id,
        generation=generation,
        status=result.status,
        reason_code=result.reason_code,
        sources_total=result.sources_total,
        sources_processed=result.sources_processed,
        sources_failed=result.sources_failed,
        items_collected=result.items_collected,
        items_analyzed=result.items_analyzed,
        items_reused=result.items_reused,
        opinion_failed=result.opinion_failed,
        relevance_failed=result.relevance_failed,
    )
