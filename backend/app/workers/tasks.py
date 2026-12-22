"""Фоновые задачи: персональная оценка и общий сбор по расписанию.

`relevance.*` не вызывают AI на уровне HTTP-запроса и не меняют глобальные
записи публикаций: результат пишется только в `user_item_scores` через
guard-репозиторий. Точка входа ITD-85 —
`relevance.score_content_unit_for_eligible_users`.

`pipeline.run_scheduled` (ITD-84) — исключение из правила выше: один общий проход
по всем активным источникам нормализует и кластеризует общие публикации, затем
запускает общий AI-анализ и постановку персональной оценки, если
`SCHEDULED_PAID_AI_ENABLED=true`.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import get_engine
from app.pipeline.lock import PipelineLockBusy
from app.pipeline.manual_run import run_manual_pipeline_run
from app.pipeline.onboarding_run import run_onboarding_initial_run
from app.pipeline.run import run_shared_pipeline
from app.services.manual_pipeline_run import (
    MANUAL_PIPELINE_RUN_TASK_NAME,
    finalize_manual_run,
    record_manual_run_lock_retry,
)
from app.services.onboarding_initial_run import (
    ONBOARDING_INITIAL_RUN_TASK_NAME,
    finalize_initial_run,
    record_lock_retry,
)
from app.services.user_relevance import (
    UserRelevanceOutcome,
    UserRelevanceStatus,
    build_default_service,
)
from app.workers.celery_app import GUEST_CLEANUP_TASK_NAME, celery_app

logger = logging.getLogger(__name__)


def _outcome_json(outcome: UserRelevanceOutcome) -> dict[str, Any]:
    return {
        "user_id": outcome.user_id,
        "kind": outcome.kind,
        "unit_id": outcome.unit_id,
        "status": outcome.status.value,
        "attempts": outcome.attempts,
        "reused": outcome.reused,
        "error": outcome.error,
    }


@celery_app.task(name="relevance.score_user_content_unit", bind=True, max_retries=3)
def score_user_content_unit_task(self, user_id: int, kind: str, unit_id: int) -> dict[str, Any]:
    """Оценить одну единицу контента для одного пользователя."""
    outcome = asyncio.run(
        build_default_service().score_user_content_unit(user_id, kind, unit_id)
    )
    if outcome.status is UserRelevanceStatus.FAILED:
        # A dispatch receipt only confirms enqueueing; a failed paid call must
        # not be acknowledged as success and then skipped by future passes.
        raise self.retry(
            exc=RuntimeError("Personal relevance calculation failed"),
            countdown=min(300, 30 * 2 ** self.request.retries),
        )
    return _outcome_json(outcome)


@celery_app.task(name="relevance.score_content_unit_for_eligible_users")
def score_content_unit_for_eligible_users_task(
    kind: str,
    unit_id: int,
    exclude_user_ids: list[int] | None = None,
) -> list[int]:
    """Поставить персональные оценки для пользователей с доступом к единице."""
    service = build_default_service()
    if exclude_user_ids is None:
        return service.score_content_unit_for_eligible_users(kind, unit_id)
    return service.score_content_unit_for_eligible_users(
        kind,
        unit_id,
        exclude_user_ids=exclude_user_ids,
    )


@celery_app.task(name="relevance.recalculate_user")
def recalculate_user_task(user_id: int) -> list[dict[str, Any]]:
    """Пересчитать только непросмотренные единицы пользователя."""
    selected = build_default_service().recalculate_unviewed_for_user(user_id)
    return [{"kind": ref.kind, "unit_id": ref.unit_id} for ref in selected]


@celery_app.task(name="relevance.recalculate_user_source")
def recalculate_user_source_task(user_id: int, source_id: int) -> list[dict[str, Any]]:
    """Пересчитать непросмотренное после активации одного источника."""
    selected = build_default_service().recalculate_unviewed_source_for_user(user_id, source_id)
    return [{"kind": ref.kind, "unit_id": ref.unit_id} for ref in selected]


@celery_app.task(name="pipeline.run_scheduled")
def run_scheduled_pipeline_task() -> dict[str, Any]:
    """Один общий проход по расписанию Beat: сбор, бесплатные стадии и AI.

    По текущему решению продукта (2026-10-29) полный автоматический AI разрешён
    без контроллера расходов: сбор, нормализация, сущности, кластеризация,
    затем существующий общий AI-этап по всему backlog и его штатная асинхронная
    постановка персональной оценки. Жёсткой денежной квоты нет, ``ai_limit`` не
    бюджет; учёт и контроль расходов — отдельная будущая работа.

    ``SCHEDULED_PIPELINE_SOURCE_LIMIT`` передаётся как ``limit`` прохода: это
    необязательный операционный предел публикаций на источник в сборе и
    нормализации, а не ``ai_limit`` и не бюджет. ``None`` (по умолчанию)
    сохраняет обычное production-поведение.

    ``SCHEDULED_PAID_AI_ENABLED=false`` — осознанный opt-out: бесплатные стадии
    выполняются, AI и постановка relevance пропускаются (`paid_ai_disabled`).

    Возвращается компактная сериализуемая статистика для результата задачи.
    Занятая блокировка — не ошибка: проход пропускается со статусом
    ``skipped_locked``. Потеря блокировки (``PipelineLockLost``) не повторяется
    автоматически и приводит к падению задачи, чтобы это было видно.
    """
    settings = get_settings()
    if not settings.scheduled_pipeline_enabled:
        logger.info(
            "Запуск по расписанию пропущен: skipped_disabled "
            "(SCHEDULED_PIPELINE_ENABLED=false)"
        )
        return {"status": "skipped_disabled", "trigger": "schedule"}
    try:
        result = asyncio.run(
            run_shared_pipeline(
                trigger="schedule",
                limit=settings.scheduled_pipeline_source_limit,
                allow_paid_ai=settings.scheduled_paid_ai_enabled,
            )
        )
    except PipelineLockBusy as exc:
        logger.info("Запуск по расписанию пропущен: %s", exc)
        return {"status": "skipped_locked", "trigger": "schedule"}
    payload = result.as_dict()
    logger.info(
        "Результат запуска по расписанию: run_id=%s status=%s sources=%s failed_sources=%s",
        payload["run_id"],
        payload["status"],
        payload["sources"],
        payload["failed_sources"],
    )
    return payload


def _default_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine())


def _handle_onboarding_lock_busy(
    task: Any,
    *,
    user_id: int,
    generation: int,
    retries: int,
    task_id: str | None,
    settings: Settings,
    exc: PipelineLockBusy,
) -> dict[str, Any]:
    """Обработать занятую общую блокировку с ограниченным backoff и fencing."""
    factory = _default_session_factory()
    max_retries = settings.onboarding_initial_run_lock_max_retries
    if retries >= max_retries:
        with factory() as session:
            updated = finalize_initial_run(
                session,
                user_id,
                generation,
                status="failed",
                reason_code="lock_busy_exhausted",
            )
        if not updated:
            return {
                "user_id": user_id,
                "generation": generation,
                "status": "stale_generation",
            }
        logger.warning(
            "Первичный запуск не дождался блокировки: user_id=%s generation=%s retries=%s",
            user_id,
            generation,
            retries,
        )
        return {
            "user_id": user_id,
            "generation": generation,
            "status": "failed",
            "reason_code": "lock_busy_exhausted",
        }

    with factory() as session:
        retry_count = record_lock_retry(
            session,
            user_id,
            generation,
            task_id=task_id,
        )
    if retry_count is None:
        return {
            "user_id": user_id,
            "generation": generation,
            "status": "stale_generation",
        }

    countdown = min(
        settings.onboarding_initial_run_lock_backoff_max_seconds,
        settings.onboarding_initial_run_lock_backoff_base_seconds * (2**retries),
    )
    logger.info(
        "Первичный запуск ждёт общую блокировку: user_id=%s generation=%s "
        "lock_retry=%s countdown=%ss",
        user_id,
        generation,
        retry_count,
        countdown,
    )
    raise task.retry(exc=exc, countdown=countdown, max_retries=max_retries)


@celery_app.task(name=ONBOARDING_INITIAL_RUN_TASK_NAME, bind=True)
def run_onboarding_initial_run_task(self, user_id: int, generation: int) -> dict[str, Any]:
    """On-demand первичный запуск контента и AI после завершения онбординга.

    Задача намеренно НЕ регистрируется в ``build_beat_schedule()``.
    Автоматические повторы выполняются только при ``PipelineLockBusy`` с
    экспоненциальным backoff до ``onboarding_initial_run_lock_max_retries``.
    """
    settings = get_settings()
    request = getattr(self, "request", None)
    raw_task_id = getattr(request, "id", None)
    task_id = str(raw_task_id) if raw_task_id is not None else None
    retries = int(getattr(request, "retries", 0) or 0)
    try:
        result = asyncio.run(
            run_onboarding_initial_run(
                user_id,
                generation,
                settings=settings,
                task_id=task_id,
            )
        )
    except PipelineLockBusy as exc:
        return _handle_onboarding_lock_busy(
            self,
            user_id=user_id,
            generation=generation,
            retries=retries,
            task_id=task_id,
            settings=settings,
            exc=exc,
        )
    return result.as_dict()


def _handle_manual_run_lock_busy(
    task: Any,
    *,
    user_id: int,
    run_id: int,
    retries: int,
    task_id: str | None,
    settings: Settings,
    exc: PipelineLockBusy,
) -> dict[str, Any]:
    """Обработать занятую общую блокировку для ручного запуска с bounded backoff."""
    factory = _default_session_factory()
    max_retries = settings.manual_pipeline_run_lock_max_retries
    if retries >= max_retries:
        with factory() as session:
            updated = finalize_manual_run(
                session,
                user_id,
                run_id,
                status="failed",
                reason_code="lock_busy_exhausted",
            )
        if not updated:
            return {
                "user_id": user_id,
                "run_id": run_id,
                "status": "stale_run",
            }
        logger.warning(
            "Ручной запуск не дождался блокировки: user_id=%s run_id=%s retries=%s",
            user_id,
            run_id,
            retries,
        )
        return {
            "user_id": user_id,
            "run_id": run_id,
            "status": "failed",
            "reason_code": "lock_busy_exhausted",
        }

    with factory() as session:
        retry_count = record_manual_run_lock_retry(
            session,
            user_id,
            run_id,
            task_id=task_id,
        )
    if retry_count is None:
        return {
            "user_id": user_id,
            "run_id": run_id,
            "status": "stale_run",
        }

    countdown = min(
        settings.manual_pipeline_run_lock_backoff_max_seconds,
        settings.manual_pipeline_run_lock_backoff_base_seconds * (2**retries),
    )
    logger.info(
        "Ручной запуск ждёт общую блокировку: user_id=%s run_id=%s lock_retry=%s countdown=%ss",
        user_id,
        run_id,
        retry_count,
        countdown,
    )
    raise task.retry(exc=exc, countdown=countdown, max_retries=max_retries)


@celery_app.task(name=MANUAL_PIPELINE_RUN_TASK_NAME, bind=True)
def run_manual_pipeline_run_task(self, user_id: int, run_id: int) -> dict[str, Any]:
    """On-demand ручной персональный запуск обновления ленты.

    Задача намеренно НЕ регистрируется в ``build_beat_schedule()``.
    Автоматические повторы выполняются только при ``PipelineLockBusy`` с
    экспоненциальным backoff до ``manual_pipeline_run_lock_max_retries``.
    """
    settings = get_settings()
    request = getattr(self, "request", None)
    raw_task_id = getattr(request, "id", None)
    task_id = str(raw_task_id) if raw_task_id is not None else None
    retries = int(getattr(request, "retries", 0) or 0)
    try:
        result = asyncio.run(
            run_manual_pipeline_run(
                user_id,
                run_id,
                settings=settings,
                task_id=task_id,
            )
        )
    except PipelineLockBusy as exc:
        return _handle_manual_run_lock_busy(
            self,
            user_id=user_id,
            run_id=run_id,
            retries=retries,
            task_id=task_id,
            settings=settings,
            exc=exc,
        )
    return result.as_dict()


@celery_app.task(name="comments.refresh_staged")
def refresh_staged_comments_task(limit: int = 50) -> dict[str, int]:
    """Поэтапное обновление комментариев (~1ч, ~6ч, ~24ч) с остановкой на stage == 3."""
    import asyncio
    from datetime import UTC, datetime

    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app.connectors.habr.client import HabrClient
    from app.connectors.reddit.client import RedditClient
    from app.connectors.youtube.parser import fetch_youtube_comments
    from app.core.config import get_settings
    from app.db.session import get_engine
    from app.models.content_cluster import ClusterItem
    from app.models.enums import SourceType
    from app.models.feed_item import FeedItem
    from app.models.source import Source
    from app.services.comments import find_items_due_for_comment_refresh, upsert_item_comments
    from app.services.community_opinion import CommunityOpinionService

    factory = sessionmaker(bind=get_engine())
    now = datetime.now(UTC)

    with factory() as db:
        due_items = find_items_due_for_comment_refresh(db, now=now, limit=limit)
        work_list: list[tuple[int, int, str, SourceType, dict]] = []
        for item, next_stage in due_items:
            src = db.get(Source, item.source_id)
            if src is None:
                continue
            work_list.append(
                (item.id, next_stage, item.external_id, src.type, item.raw_payload or {})
            )

    if not work_list:
        return {"checked": 0, "updated": 0}

    settings = get_settings()
    yt_key = settings.youtube_api_key.get_secret_value()
    opinion_service = CommunityOpinionService(factory)
    updated = 0

    async def _run_batch() -> None:
        nonlocal updated
        for item_id, next_stage, ext_id, source_type, _payload in work_list:
            raw_comments = []
            try:
                if source_type is SourceType.HABR:
                    raw_comments = await HabrClient().get_article_comments(ext_id)
                elif source_type is SourceType.REDDIT:
                    with RedditClient() as rc:
                        raw_comments = rc.fetch_post_comments(ext_id)
                elif source_type is SourceType.YOUTUBE and yt_key:
                    raw_comments = fetch_youtube_comments(ext_id, api_key=yt_key)
            except Exception as exc:
                logger.warning(
                    "Ошибка поэтапного обновления комментариев для feed_item_id=%s: %s",
                    item_id,
                    exc,
                )

            with factory() as db:
                if raw_comments:
                    upsert_item_comments(db, feed_item_id=item_id, raw_comments=raw_comments)
                    updated += 1
                item_row = db.get(FeedItem, item_id)
                if item_row is not None:
                    item_row.comment_refresh_stage = next_stage
                    item_row.last_comments_synced_at = datetime.now(UTC)
                cluster_id = db.scalar(
                    select(ClusterItem.cluster_id).where(ClusterItem.feed_item_id == item_id)
                )
                db.commit()

            await opinion_service.refresh_for_feed_item(item_id)
            if cluster_id is not None:
                await opinion_service.refresh_for_cluster(cluster_id)

    asyncio.run(_run_batch())
    return {"checked": len(work_list), "updated": updated}


@celery_app.task(name=GUEST_CLEANUP_TASK_NAME)
def cleanup_expired_guests_task() -> dict[str, Any]:
    """Maintenance-задача очистки истёкших невостребованных гостевых воркспейсов.

    Независима от SCHEDULED_PIPELINE_ENABLED: никогда не импортирует и не запускает
    коллекторы, AI-провайдеров или общий пайплайн; удаляет только персональный слой.
    """
    settings = get_settings()
    if not settings.guest_cleanup_enabled:
        return {"status": "skipped_disabled", "deleted": 0}
    from app.services.auth import cleanup_expired_guests

    factory = _default_session_factory()
    with factory() as session:
        result = cleanup_expired_guests(
            session,
            retention_days=settings.guest_retention_days,
            batch_size=settings.guest_cleanup_batch_size,
        )
    logger.info(
        "Очистка истёкших гостей: status=%s checked=%s deleted=%s",
        result["status"],
        result["checked"],
        result["deleted"],
    )
    return result
