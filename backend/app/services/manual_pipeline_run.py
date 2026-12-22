"""Сервис управления ручным персональным запуском обновления ленты.

Гарантирует:
- атомарную сериализацию запусков на аккаунт (блокировка ``users FOR UPDATE`` +
  частичный уникальный индекс ``uq_user_manual_runs_one_active_per_user`` +
  восстановление после ``IntegrityError``);
- строгий порядок проверок: ``active_run`` -> ``no_active_sources`` ->
  ``daily_limit`` -> ``cooldown``;
- 15-минутный cooldown только от ``completed`` / ``completed_with_warnings``
  (ручного или первичного запуска онбординга; ``failed`` cooldown не включает);
- суточную квоту за календарный день UTC (сброс в ``00:00 UTC``), учитывающую
  все ручные попытки (включая ``failed``) и не-``skipped`` запуск онбординга;
- строгое read-only чтение ``user_initial_runs`` (FR-008);
- ленивое завершение зависших ``user_manual_runs`` по таймауту (``stalled_timeout``);
- защиту переходов воркера по ``(id, user_id, status)``.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.user import User
from app.models.user_initial_run import UserInitialRun
from app.models.user_manual_run import UserManualRun
from app.models.user_source import UserSource
from app.schemas.pipeline import (
    ACTIVE_MANUAL_RUN_STATUSES,
    ALLOWED_MANUAL_RUN_REASON_CODES,
    COOLDOWN_MANUAL_RUN_STATUSES,
    TERMINAL_MANUAL_RUN_STATUSES,
    ManualRunActiveSource,
    ManualRunBlockReason,
    ManualRunErrorPayload,
    ManualRunReasonCode,
    ManualRunStatus,
    ManualRunStatusResponse,
    ManualRunSummary,
    TerminalManualRunStatus,
    resolve_manual_run_block_detail,
    resolve_manual_run_message,
)

logger = logging.getLogger(__name__)

MANUAL_PIPELINE_RUN_TASK_NAME = "pipeline.run_manual_pipeline_run"

ManualRunTaskDispatcher = Callable[[int, int], str | None]


class ManualRunBlockedError(Exception):
    """Ручной запуск временно или структурно заблокирован правилами доступности."""

    def __init__(
        self,
        *,
        status_code: int,
        payload: ManualRunErrorPayload,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(payload.detail)
        self.status_code = status_code
        self.payload = payload
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True, slots=True)
class ManualRunActionResult:
    """Результат команды ручного запуска с признаком реальной постановки в очередь."""

    response: ManualRunStatusResponse
    enqueued: bool


@dataclass(frozen=True, slots=True)
class _AvailabilitySnapshot:
    response: ManualRunStatusResponse
    retry_after_seconds: int | None


def default_manual_task_dispatcher(user_id: int, run_id: int) -> str | None:
    """Ставит on-demand Celery-задачу ручного обновления без импорта брокера на старте."""
    from app.workers.celery_app import celery_app

    async_result = celery_app.send_task(
        MANUAL_PIPELINE_RUN_TASK_NAME,
        args=[user_id, run_id],
    )
    task_id = getattr(async_result, "id", None)
    return str(task_id) if task_id is not None else None


def get_manual_run_status(
    session: Session,
    user_id: int,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
    bypass_limits: bool = False,
) -> ManualRunStatusResponse:
    """Возвращает статус последнего ручного запуска и текущую доступность нового запуска.

    Лениво завершает зависшую запись в ``user_manual_runs`` по таймауту.
    ``user_initial_runs`` читается строго read-only; сбор и AI никогда не запускаются.
    """
    conf = settings or get_settings()
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()
    _expire_stale_active_manual_run(session, user_id, settings=conf, now=current_time)
    snapshot = _build_availability_snapshot(
        session,
        user_id,
        settings=conf,
        now=current_time,
        bypass_limits=bypass_limits,
    )
    return snapshot.response


def trigger_manual_run(
    session: Session,
    user_id: int,
    *,
    settings: Settings | None = None,
    dispatcher: ManualRunTaskDispatcher | None = None,
    now: datetime | None = None,
    bypass_limits: bool = False,
) -> ManualRunActionResult:
    """Атомарно проверяет доступность, создаёт ``user_manual_runs`` и ставит задачу в очередь."""
    conf = settings or get_settings()
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()

    _lock_user(session, user_id)
    tx_ended = _expire_stale_active_manual_run(session, user_id, settings=conf, now=current_time)
    if tx_ended:
        # Любое завершение транзакции (commit или rollback) освобождает блокировку
        # строки users; берём её заново перед повторной проверкой инвариантов и вставкой.
        _lock_user(session, user_id)

    sources_total = _count_active_sources(session, user_id)
    snapshot = _build_availability_snapshot(
        session,
        user_id,
        settings=conf,
        now=current_time,
        active_sources_count=sources_total,
        bypass_limits=bypass_limits,
    )
    if not snapshot.response.can_run:
        session.rollback()
        raise _build_blocked_error(snapshot)

    row = UserManualRun(
        user_id=user_id,
        status="queued",
        lock_retry_count=0,
        sources_total=sources_total,
        sources_processed=0,
        sources_failed=0,
        items_collected=0,
        items_analyzed=0,
        items_reused=0,
        scores_updated=0,
        reason_code=None,
        task_id=None,
        queued_at=current_time,
        started_at=None,
        completed_at=None,
        created_at=current_time,
        updated_at=current_time,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise _recover_blocked_after_integrity_error(
            session,
            user_id,
            settings=conf,
            now=current_time,
            original_exc=exc,
            bypass_limits=bypass_limits,
        ) from exc

    run_id = row.id
    return _dispatch_committed_run(
        session,
        user_id=user_id,
        run_id=run_id,
        settings=conf,
        dispatcher=dispatcher or default_manual_task_dispatcher,
        now=now,
        bypass_limits=bypass_limits,
    )


def claim_manual_run(
    session: Session,
    user_id: int,
    run_id: int,
    *,
    sources_total: int | None = None,
    task_id: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Атомарно переводит ручной запуск из ``queued`` в ``running`` с проверкой владельца."""
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()
    values: dict[str, object] = {
        "status": "running",
        "reason_code": None,
        "started_at": current_time,
        "completed_at": None,
        "updated_at": current_time,
    }
    if sources_total is not None:
        values["sources_total"] = sources_total
    if task_id is not None:
        values["task_id"] = task_id[:128]

    result = session.execute(
        update(UserManualRun)
        .where(
            UserManualRun.id == run_id,
            UserManualRun.user_id == user_id,
            UserManualRun.status == "queued",
        )
        .values(**values)
    )
    session.commit()
    return bool(result.rowcount)


def touch_manual_run_heartbeat(
    session: Session,
    user_id: int,
    run_id: int,
    *,
    sources_total: int | None = None,
    sources_processed: int | None = None,
    sources_failed: int | None = None,
    items_collected: int | None = None,
    items_analyzed: int | None = None,
    items_reused: int | None = None,
    scores_updated: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Обновляет heartbeat и счётчики для активного ручного запуска в статусе ``running``."""
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()
    values: dict[str, object] = {"updated_at": current_time}
    _apply_counters(
        values,
        sources_total=sources_total,
        sources_processed=sources_processed,
        sources_failed=sources_failed,
        items_collected=items_collected,
        items_analyzed=items_analyzed,
        items_reused=items_reused,
        scores_updated=scores_updated,
    )
    result = session.execute(
        update(UserManualRun)
        .where(
            UserManualRun.id == run_id,
            UserManualRun.user_id == user_id,
            UserManualRun.status == "running",
        )
        .values(**values)
    )
    session.commit()
    return bool(result.rowcount)


def record_manual_run_lock_retry(
    session: Session,
    user_id: int,
    run_id: int,
    *,
    task_id: str | None = None,
    now: datetime | None = None,
) -> int | None:
    """Фиксирует ожидание общей блокировки и возвращает новый ``lock_retry_count``.

    Возвращает ``None``, если запуск больше не находится в статусе ``queued``.
    """
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()
    values: dict[str, object] = {
        "reason_code": "waiting_for_lock",
        "lock_retry_count": UserManualRun.lock_retry_count + 1,
        "updated_at": current_time,
    }
    if task_id is not None:
        values["task_id"] = task_id[:128]

    result = session.execute(
        update(UserManualRun)
        .where(
            UserManualRun.id == run_id,
            UserManualRun.user_id == user_id,
            UserManualRun.status == "queued",
        )
        .values(**values)
    )
    if not result.rowcount:
        session.rollback()
        return None
    session.commit()
    return session.scalar(
        select(UserManualRun.lock_retry_count).where(
            UserManualRun.id == run_id,
            UserManualRun.user_id == user_id,
        )
    )


def finalize_manual_run(
    session: Session,
    user_id: int,
    run_id: int,
    *,
    status: TerminalManualRunStatus,
    reason_code: ManualRunReasonCode | None = None,
    sources_total: int | None = None,
    sources_processed: int | None = None,
    sources_failed: int | None = None,
    items_collected: int | None = None,
    items_analyzed: int | None = None,
    items_reused: int | None = None,
    scores_updated: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Фиксирует терминальный статус активного ручного запуска без перезаписи готовых итогов."""
    if status not in TERMINAL_MANUAL_RUN_STATUSES:
        raise ValueError(f"Недопустимый терминальный статус: {status}")
    if reason_code is not None and reason_code not in ALLOWED_MANUAL_RUN_REASON_CODES:
        raise ValueError(f"Недопустимый код причины: {reason_code}")

    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()
    values: dict[str, object] = {
        "status": status,
        "reason_code": reason_code,
        "completed_at": current_time,
        "updated_at": current_time,
    }
    _apply_counters(
        values,
        sources_total=sources_total,
        sources_processed=sources_processed,
        sources_failed=sources_failed,
        items_collected=items_collected,
        items_analyzed=items_analyzed,
        items_reused=items_reused,
        scores_updated=scores_updated,
    )
    result = session.execute(
        update(UserManualRun)
        .where(
            UserManualRun.id == run_id,
            UserManualRun.user_id == user_id,
            UserManualRun.status.in_(tuple(ACTIVE_MANUAL_RUN_STATUSES)),
        )
        .values(**values)
    )
    session.commit()
    return bool(result.rowcount)


def _dispatch_committed_run(
    session: Session,
    *,
    user_id: int,
    run_id: int,
    settings: Settings,
    dispatcher: ManualRunTaskDispatcher,
    now: datetime | None,
    bypass_limits: bool = False,
) -> ManualRunActionResult:
    """Отправляет уже зафиксированный ручной запуск в брокер вне транзакции БД."""
    try:
        task_id = dispatcher(user_id, run_id)
    except Exception as exc:
        logger.warning(
            "Не удалось поставить ручное обновление ленты в очередь: "
            "user_id=%s run_id=%s error=%s",
            user_id,
            run_id,
            type(exc).__name__,
        )
        fail_time = _normalize_utc_naive(now) if now is not None else _utc_now()
        session.execute(
            update(UserManualRun)
            .where(
                UserManualRun.id == run_id,
                UserManualRun.user_id == user_id,
                UserManualRun.status == "queued",
            )
            .values(
                status="failed",
                reason_code="dispatch_failed",
                completed_at=fail_time,
                updated_at=fail_time,
            )
        )
        session.commit()
        snapshot = _build_availability_snapshot(
            session,
            user_id,
            settings=settings,
            now=fail_time,
            bypass_limits=bypass_limits,
        )
        return ManualRunActionResult(response=snapshot.response, enqueued=False)

    if task_id:
        session.execute(
            update(UserManualRun)
            .where(
                UserManualRun.id == run_id,
                UserManualRun.user_id == user_id,
                UserManualRun.task_id.is_(None),
            )
            .values(task_id=task_id[:128])
        )
        session.commit()

    response_time = _normalize_utc_naive(now) if now is not None else _utc_now()
    snapshot = _build_availability_snapshot(
        session,
        user_id,
        settings=settings,
        now=response_time,
        bypass_limits=bypass_limits,
    )
    return ManualRunActionResult(response=snapshot.response, enqueued=True)


def _recover_blocked_after_integrity_error(
    session: Session,
    user_id: int,
    *,
    settings: Settings,
    now: datetime,
    original_exc: IntegrityError,
    bypass_limits: bool = False,
) -> ManualRunBlockedError:
    """Превращает гонку по ``uq_user_manual_runs_one_active_per_user`` в честный 409/429."""
    snapshot = _build_availability_snapshot(
        session,
        user_id,
        settings=settings,
        now=now,
        bypass_limits=bypass_limits,
    )
    if not snapshot.response.can_run:
        return _build_blocked_error(snapshot)
    raise original_exc


def _build_blocked_error(snapshot: _AvailabilitySnapshot) -> ManualRunBlockedError:
    response = snapshot.response
    block_reason = response.block_reason
    if block_reason is None:
        raise RuntimeError("Попытка сформировать ManualRunBlockedError без причины блокировки")
    status_code = 409 if block_reason in ("active_run", "no_active_sources") else 429
    retry_after = snapshot.retry_after_seconds if status_code == 429 else None
    payload = ManualRunErrorPayload(
        detail=resolve_manual_run_block_detail(
            block_reason,
            active_run_source=response.active_run_source,
        ),
        code=block_reason,
        block_reason=block_reason,
        active_run_source=response.active_run_source,
        retry_after_seconds=retry_after,
        cooldown_until=response.cooldown_until,
        daily_runs_used=response.daily_runs_used,
        daily_runs_limit=response.daily_runs_limit,
        daily_runs_remaining=response.daily_runs_remaining,
        daily_quota_resets_at=response.daily_quota_resets_at,
    )
    return ManualRunBlockedError(
        status_code=status_code,
        payload=payload,
        retry_after_seconds=retry_after,
    )


def _build_availability_snapshot(
    session: Session,
    user_id: int,
    *,
    settings: Settings,
    now: datetime,
    active_sources_count: int | None = None,
    bypass_limits: bool = False,
) -> _AvailabilitySnapshot:
    """Вычисляет статус последнего запуска, cooldown, дневную квоту UTC и блокировку."""
    sources_count = (
        active_sources_count
        if active_sources_count is not None
        else _count_active_sources(session, user_id)
    )
    latest_manual = _load_latest_manual_run(session, user_id)
    active_manual = _load_active_manual_run(session, user_id)
    # Строго read-only чтение user_initial_runs (FR-008): без блокировок и без мутаций.
    onboarding_row = _load_onboarding_run_readonly(session, user_id)

    utc_day_start = datetime(now.year, now.month, now.day, 0, 0, 0)
    utc_day_end = utc_day_start + timedelta(days=1)
    daily_quota_resets_at: datetime | None = None if bypass_limits else utc_day_end

    manual_runs_today = _count_manual_runs_in_window(
        session,
        user_id,
        window_start=utc_day_start,
        window_end=utc_day_end,
    )
    onboarding_runs_today = _count_onboarding_run_in_window(
        onboarding_row,
        window_start=utc_day_start,
        window_end=utc_day_end,
    )
    daily_runs_limit = settings.manual_pipeline_run_daily_limit
    daily_runs_used = manual_runs_today + onboarding_runs_today
    daily_runs_remaining = max(0, daily_runs_limit - daily_runs_used)

    if bypass_limits:
        cooldown_seconds = 0
        cooldown_until = None
        cooldown_remaining_seconds = 0
    else:
        cooldown_seconds = settings.manual_pipeline_run_cooldown_seconds
        cooldown_until, cooldown_remaining_seconds = _compute_cooldown(
            session,
            user_id,
            onboarding_row=onboarding_row,
            cooldown_seconds=cooldown_seconds,
            now=now,
        )

    onboarding_active = _is_onboarding_active(onboarding_row, settings=settings, now=now)
    block_reason: ManualRunBlockReason | None = None
    active_run_source: ManualRunActiveSource | None = None
    retry_after_seconds: int | None = None

    if active_manual is not None:
        block_reason = "active_run"
        active_run_source = "manual"
    elif onboarding_active:
        block_reason = "active_run"
        active_run_source = "onboarding"
    elif sources_count == 0:
        block_reason = "no_active_sources"
    elif not bypass_limits and daily_runs_remaining == 0:
        block_reason = "daily_limit"
        retry_after_seconds = max(1, math.ceil((utc_day_end - now).total_seconds()))
    elif not bypass_limits and cooldown_remaining_seconds > 0:
        block_reason = "cooldown"
        retry_after_seconds = max(1, cooldown_remaining_seconds)

    response = ManualRunStatusResponse(
        can_run=block_reason is None,
        block_reason=block_reason,
        active_run_source=active_run_source,
        cooldown_seconds=cooldown_seconds,
        cooldown_until=cooldown_until,
        cooldown_remaining_seconds=cooldown_remaining_seconds,
        daily_runs_used=daily_runs_used,
        daily_runs_limit=daily_runs_limit,
        daily_runs_remaining=daily_runs_remaining,
        daily_quota_resets_at=daily_quota_resets_at,
        last_run=_build_summary(latest_manual) if latest_manual is not None else None,
    )
    return _AvailabilitySnapshot(response=response, retry_after_seconds=retry_after_seconds)


def _expire_stale_active_manual_run(
    session: Session,
    user_id: int,
    *,
    settings: Settings,
    now: datetime,
) -> bool:
    """Лениво переводит зависший ``user_manual_runs`` в ``failed (stalled_timeout)``.

    Возвращает ``True``, если внутри была завершена транзакция (``commit`` или
    ``rollback``), чтобы вызывающий код с ``users FOR UPDATE`` заново взял блокировку.
    """
    row = _load_active_manual_run(session, user_id)
    if row is None:
        return False
    if row.status == "queued":
        timeout = settings.manual_pipeline_run_queued_timeout_seconds
    elif row.status == "running":
        timeout = settings.manual_pipeline_run_running_timeout_seconds
    else:
        return False

    cutoff = now - timedelta(seconds=timeout)
    if _normalize_utc_naive(row.updated_at) >= cutoff:
        return False

    result = session.execute(
        update(UserManualRun)
        .where(
            UserManualRun.id == row.id,
            UserManualRun.user_id == user_id,
            UserManualRun.status == row.status,
            UserManualRun.updated_at < cutoff,
        )
        .values(
            status="failed",
            reason_code="stalled_timeout",
            completed_at=now,
            updated_at=now,
        )
    )
    if result.rowcount:
        session.commit()
        return True
    session.rollback()
    return True


def _compute_cooldown(
    session: Session,
    user_id: int,
    *,
    onboarding_row: UserInitialRun | None,
    cooldown_seconds: int,
    now: datetime,
) -> tuple[datetime | None, int]:
    if cooldown_seconds <= 0:
        return None, 0

    anchors: list[datetime] = []
    manual_completed_at = session.scalar(
        select(UserManualRun.completed_at)
        .where(
            UserManualRun.user_id == user_id,
            UserManualRun.status.in_(tuple(COOLDOWN_MANUAL_RUN_STATUSES)),
            UserManualRun.completed_at.is_not(None),
        )
        .order_by(UserManualRun.completed_at.desc(), UserManualRun.id.desc())
        .limit(1)
    )
    if manual_completed_at is not None:
        anchors.append(_normalize_utc_naive(manual_completed_at))

    if (
        onboarding_row is not None
        and onboarding_row.status in COOLDOWN_MANUAL_RUN_STATUSES
        and onboarding_row.completed_at is not None
    ):
        anchors.append(_normalize_utc_naive(onboarding_row.completed_at))

    if not anchors:
        return None, 0

    cooldown_until = max(anchors) + timedelta(seconds=cooldown_seconds)
    if cooldown_until <= now:
        return None, 0
    remaining = max(1, math.ceil((cooldown_until - now).total_seconds()))
    return cooldown_until, remaining


def _is_onboarding_active(
    row: UserInitialRun | None,
    *,
    settings: Settings,
    now: datetime,
) -> bool:
    if row is None:
        return False
    if row.status == "queued":
        timeout = settings.onboarding_initial_run_queued_timeout_seconds
    elif row.status == "running":
        timeout = settings.onboarding_initial_run_running_timeout_seconds
    else:
        return False
    return (now - _normalize_utc_naive(row.updated_at)) <= timedelta(seconds=timeout)


def _count_manual_runs_in_window(
    session: Session,
    user_id: int,
    *,
    window_start: datetime,
    window_end: datetime,
) -> int:
    count = session.scalar(
        select(func.count(UserManualRun.id)).where(
            UserManualRun.user_id == user_id,
            UserManualRun.created_at >= window_start,
            UserManualRun.created_at < window_end,
        )
    )
    return int(count or 0)


def _count_onboarding_run_in_window(
    row: UserInitialRun | None,
    *,
    window_start: datetime,
    window_end: datetime,
) -> int:
    if row is None or row.status == "skipped":
        return 0
    anchor = row.queued_at if row.queued_at is not None else row.created_at
    if anchor is None:
        return 0
    normalized = _normalize_utc_naive(anchor)
    return 1 if window_start <= normalized < window_end else 0


def _build_summary(row: UserManualRun) -> ManualRunSummary:
    status = cast(ManualRunStatus, row.status)
    reason_code = _normalize_reason_code(row.reason_code)
    has_updates = row.items_collected > 0 or row.items_analyzed > 0 or row.scores_updated > 0
    return ManualRunSummary(
        id=row.id,
        status=status,
        is_active=status in ACTIVE_MANUAL_RUN_STATUSES,
        has_updates=has_updates,
        sources_total=row.sources_total,
        sources_processed=row.sources_processed,
        sources_failed=row.sources_failed,
        items_collected=row.items_collected,
        items_analyzed=row.items_analyzed,
        items_reused=row.items_reused,
        scores_updated=row.scores_updated,
        reason_code=reason_code,
        message=resolve_manual_run_message(status, reason_code, has_updates=has_updates),
        queued_at=row.queued_at,
        started_at=row.started_at,
        completed_at=row.completed_at,
        updated_at=row.updated_at,
    )


def _normalize_reason_code(raw: str | None) -> ManualRunReasonCode | None:
    if raw is None or raw not in ALLOWED_MANUAL_RUN_REASON_CODES:
        return None
    return cast(ManualRunReasonCode, raw)


def _apply_counters(
    values: dict[str, object],
    *,
    sources_total: int | None,
    sources_processed: int | None,
    sources_failed: int | None,
    items_collected: int | None,
    items_analyzed: int | None,
    items_reused: int | None,
    scores_updated: int | None,
) -> None:
    for key, val in (
        ("sources_total", sources_total),
        ("sources_processed", sources_processed),
        ("sources_failed", sources_failed),
        ("items_collected", items_collected),
        ("items_analyzed", items_analyzed),
        ("items_reused", items_reused),
        ("scores_updated", scores_updated),
    ):
        if val is not None:
            values[key] = val


def _lock_user(session: Session, user_id: int) -> None:
    session.execute(select(User.id).where(User.id == user_id).with_for_update())


def _load_latest_manual_run(session: Session, user_id: int) -> UserManualRun | None:
    return session.scalar(
        select(UserManualRun)
        .where(UserManualRun.user_id == user_id)
        .order_by(UserManualRun.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


def _load_active_manual_run(session: Session, user_id: int) -> UserManualRun | None:
    return session.scalar(
        select(UserManualRun)
        .where(
            UserManualRun.user_id == user_id,
            UserManualRun.status.in_(tuple(ACTIVE_MANUAL_RUN_STATUSES)),
        )
        .order_by(UserManualRun.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


def _load_onboarding_run_readonly(session: Session, user_id: int) -> UserInitialRun | None:
    return session.scalar(
        select(UserInitialRun)
        .where(UserInitialRun.user_id == user_id)
        .execution_options(populate_existing=True)
    )


def _count_active_sources(session: Session, user_id: int) -> int:
    count = session.scalar(
        select(func.count(UserSource.id)).where(
            UserSource.user_id == user_id,
            UserSource.enabled.is_(True),
        )
    )
    return int(count or 0)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _normalize_utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)
