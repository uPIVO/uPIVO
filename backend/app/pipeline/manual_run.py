"""Тонкая обёртка ручного персонального запуска обновления ленты.

Делегирует выполнение общему user-scoped оркестратору
``app.pipeline.personal_run.run_personal_pipeline`` с сохранением всех
инвариантов ``user_manual_runs`` (отсутствие активных транзакций во время
сетевых/LLM-вызовов, защита переходов по ``(id, user_id, status)``, проброс
``PipelineLockBusy`` в Celery-задачу для bounded backoff).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.importance import ImportanceService
from app.ai.service import SummarizationService
from app.core.config import Settings, get_settings
from app.models.user_manual_run import UserManualRun
from app.pipeline.analysis import Dispatch
from app.pipeline.lock import RunLock
from app.pipeline.personal_run import (
    PersonalRunCounters,
    PersonalRunReasonCode,
    run_personal_pipeline,
)
from app.pipeline.run import _normalize_and_cluster
from app.schemas.pipeline import ManualRunReasonCode
from app.services.collect import collect_for_user
from app.services.community_opinion import CommunityOpinionService
from app.services.manual_pipeline_run import (
    claim_manual_run,
    finalize_manual_run,
    touch_manual_run_heartbeat,
)
from app.services.user_relevance import UserRelevanceService


@dataclass(frozen=True, slots=True)
class ManualPipelineRunResult:
    """Компактный сериализуемый итог ручного персонального прогона."""

    user_id: int
    run_id: int
    status: str
    reason_code: ManualRunReasonCode | None = None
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
            "run_id": self.run_id,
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


class _ManualRunStateAdapter:
    """Адаптер переходов ``user_manual_runs`` с защитой ``(id, user_id, status)``."""

    def __init__(self, user_id: int, run_id: int) -> None:
        self._user_id = user_id
        self._run_id = run_id

    def is_queued(self, factory: sessionmaker[Session]) -> bool:
        with factory() as session:
            row_status = session.scalar(
                select(UserManualRun.status).where(
                    UserManualRun.id == self._run_id,
                    UserManualRun.user_id == self._user_id,
                )
            )
        return row_status == "queued"

    def claim(
        self,
        factory: sessionmaker[Session],
        *,
        sources_total: int,
        task_id: str | None,
    ) -> bool:
        with factory() as session:
            return claim_manual_run(
                session,
                self._user_id,
                self._run_id,
                sources_total=sources_total,
                task_id=task_id,
            )

    def touch(
        self,
        factory: sessionmaker[Session],
        counters: PersonalRunCounters,
    ) -> bool:
        with factory() as session:
            return touch_manual_run_heartbeat(
                session,
                self._user_id,
                self._run_id,
                **counters.as_manual_kwargs(),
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
            return finalize_manual_run(
                session,
                self._user_id,
                self._run_id,
                status=status,  # type: ignore[arg-type]
                reason_code=reason_code,
                **counters.as_manual_kwargs(),
            )


async def run_manual_pipeline_run(
    user_id: int,
    run_id: int,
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
) -> ManualPipelineRunResult:
    """Выполнить ограниченный ручной персональный прогон для пользователя и ``run_id``."""
    conf = settings or get_settings()
    result = await run_personal_pipeline(
        user_id,
        adapter=_ManualRunStateAdapter(user_id, run_id),
        source_limit=conf.manual_pipeline_run_source_limit,
        ai_limit=conf.manual_pipeline_run_ai_limit,
        enrichment_concurrency=conf.manual_pipeline_run_enrichment_concurrency,
        empty_sources_status="failed",
        stale_status="stale_run",
        run_label="ручного запуска",
        run_context=f"user_id={user_id} run_id={run_id}",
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
    return ManualPipelineRunResult(
        user_id=result.user_id,
        run_id=run_id,
        status=result.status,
        reason_code=result.reason_code,
        sources_total=result.sources_total,
        sources_processed=result.sources_processed,
        sources_failed=result.sources_failed,
        items_collected=result.items_collected,
        items_analyzed=result.items_analyzed,
        items_reused=result.items_reused,
        scores_updated=result.scores_updated,
        opinion_failed=result.opinion_failed,
        relevance_failed=result.relevance_failed,
    )
