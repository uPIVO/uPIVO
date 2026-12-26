"""Сервис управления однократным первичным запуском контента после онбординга.

Гарантирует:
- атомарную однократность на аккаунт (блокировка users FOR UPDATE + UNIQUE(user_id)
  + восстановление после IntegrityError);
- защиту от устаревших воркеров через поколение generation;
- ленивое завершение зависших queued/running запусков по таймауту (без Celery Beat);
- ограниченный ручной повтор только из failed и не более max_manual_retries раз.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.user import User
from app.models.user_initial_run import UserInitialRun
from app.models.user_interest import UserInterest
from app.models.user_source import UserSource
from app.schemas.catalog import SourceAttachRequest
from app.schemas.interest import InterestCreateRequest
from app.schemas.onboarding import (
    ACTIVE_INITIAL_RUN_STATUSES,
    ALLOWED_REASON_CODES,
    TERMINAL_INITIAL_RUN_STATUSES,
    InitialRunReasonCode,
    InitialRunStatus,
    InitialRunStatusResponse,
    TerminalInitialRunStatus,
    resolve_initial_run_message,
)
from app.services.source_parsing import parse_source_input
from app.services.source_verification import GuestIP, verify_and_resolve_source
from app.services.user_interests import normalize_interest_text
from app.services.user_sources import (
    _EXTERNAL_ID_TYPES,
    SourceQuotaExceededError,
    _get_or_create_source,
    _has_health_columns,
    _identity_from_resolved,
    _SourceIdentity,
)

logger = logging.getLogger(__name__)

ONBOARDING_INITIAL_RUN_TASK_NAME = "pipeline.run_onboarding_initial_run"
GUEST_CLIENT_KEY_REPLAY_WINDOW_SECONDS = 60

TaskDispatcher = Callable[[int, int], str | None]


class InitialRunRetryConflictError(Exception):
    """Повторный запуск первичной синхронизации недоступен в текущем состоянии."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class GuestOnboardingConflictError(Exception):
    """Конфликт при завершении гостевого онбординга (HTTP 409)."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True, slots=True)
class InitialRunActionResult:
    """Результат команды запуска или повтора с признаком реальной постановки в очередь."""

    response: InitialRunStatusResponse
    enqueued: bool


@dataclass(frozen=True, slots=True)
class GuestOnboardingActionResult:
    """Результат завершения гостевого онбординга."""

    user_id: int
    is_guest: bool
    response: InitialRunStatusResponse
    enqueued: bool
    issue_cookie: bool
    replayed: bool


def resolve_guest_client_key_hash(client_key: str) -> str:
    """Вычисляет lowercase hex SHA-256 от клиентского ключа идемпотентности."""
    return hashlib.sha256(client_key.strip().encode("ascii")).hexdigest()


def default_task_dispatcher(user_id: int, generation: int) -> str | None:
    """Ставит on-demand Celery-задачу первичного запуска без импорта broker на старте модуля."""
    from app.workers.celery_app import celery_app

    async_result = celery_app.send_task(
        ONBOARDING_INITIAL_RUN_TASK_NAME,
        args=[user_id, generation],
    )
    task_id = getattr(async_result, "id", None)
    return str(task_id) if task_id is not None else None


def get_initial_run_status(
    session: Session,
    user_id: int,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> InitialRunStatusResponse:
    """Возвращает сохранённый статус первичного запуска без создания записи для старых аккаунтов.

    При превышении таймаута heartbeat лениво переводит queued/running в failed (stalled_timeout).
    Никогда не запускает сбор источников или AI-анализ.
    """
    conf = settings or get_settings()
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()
    row = session.scalar(select(UserInitialRun).where(UserInitialRun.user_id == user_id))
    if row is None:
        return _build_status_response(None, settings=conf)
    row = _expire_if_stale(session, row, settings=conf, now=current_time)
    return _build_status_response(row, settings=conf)


def complete_onboarding(
    session: Session,
    user_id: int,
    *,
    settings: Settings | None = None,
    dispatcher: TaskDispatcher | None = None,
    now: datetime | None = None,
) -> InitialRunActionResult:
    """Атомарно фиксирует завершение онбординга и ставит однократную задачу в очередь."""
    conf = settings or get_settings()
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()

    _lock_user(session, user_id)
    existing = _load_run(session, user_id, for_update=True)
    if existing is not None:
        response = _response_releasing_lock_if_fresh(
            session, existing, settings=conf, now=current_time
        )
        return InitialRunActionResult(response=response, enqueued=False)

    sources_total = _count_active_sources(session, user_id)
    if sources_total == 0:
        row = UserInitialRun(
            user_id=user_id,
            status="skipped",
            generation=1,
            manual_retry_count=0,
            lock_retry_count=0,
            sources_total=0,
            sources_processed=0,
            sources_failed=0,
            items_collected=0,
            items_analyzed=0,
            items_reused=0,
            reason_code="no_active_sources",
            task_id=None,
            queued_at=None,
            started_at=None,
            completed_at=current_time,
            created_at=current_time,
            updated_at=current_time,
        )
        session.add(row)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            return _recover_after_integrity_error(session, user_id, settings=conf, now=current_time)
        session.refresh(row)
        return InitialRunActionResult(
            response=_build_status_response(row, settings=conf),
            enqueued=False,
        )

    row = UserInitialRun(
        user_id=user_id,
        status="queued",
        generation=1,
        manual_retry_count=0,
        lock_retry_count=0,
        sources_total=sources_total,
        sources_processed=0,
        sources_failed=0,
        items_collected=0,
        items_analyzed=0,
        items_reused=0,
        reason_code=None,
        task_id=None,
        queued_at=current_time,
        started_at=None,
        completed_at=None,
        created_at=current_time,
        updated_at=current_time,
    )
    generation = row.generation
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return _recover_after_integrity_error(session, user_id, settings=conf, now=current_time)

    return _dispatch_committed_run(
        session,
        user_id=user_id,
        generation=generation,
        settings=conf,
        dispatcher=dispatcher or default_task_dispatcher,
        now=now,
    )


def complete_guest_onboarding(
    session: Session,
    *,
    client_key: str,
    sources: Sequence[SourceAttachRequest],
    interests: Sequence[InterestCreateRequest],
    current_user: User | None = None,
    client_ip: str = "unknown",
    policy_check: Callable[[], str] | None = None,
    settings: Settings | None = None,
    dispatcher: TaskDispatcher | None = None,
    now: datetime | None = None,
) -> GuestOnboardingActionResult:
    """Атомарно создаёт гостевой воркспейс после онбординга и ставит первичный запуск.

    Все проверки политики, валидации и SSRF-защищённой верификации источников выполняются
    до любых записей в БД и вне открытой write-транзакции.
    """
    conf = settings or get_settings()
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()

    if current_user is not None:
        if not current_user.is_guest:
            raise GuestOnboardingConflictError(
                "Для зарегистрированного аккаунта используйте /api/onboarding/complete"
            )
        return GuestOnboardingActionResult(
            user_id=current_user.id,
            is_guest=True,
            response=get_initial_run_status(
                session, current_user.id, settings=conf, now=current_time
            ),
            enqueued=False,
            issue_cookie=False,
            replayed=True,
        )

    client_key_hash = resolve_guest_client_key_hash(client_key)
    existing_guest = _find_user_by_guest_client_key_hash(session, client_key_hash)
    if existing_guest is not None:
        return _handle_client_key_replay(
            session, existing_guest, settings=conf, now=current_time
        )

    # Закрываем read-транзакцию перед проверкой политики и внешними сетевыми вызовами.
    if session.in_transaction():
        session.rollback()

    effective_ip = policy_check() if policy_check is not None else client_ip

    source_identities = _verify_and_deduplicate_sources(sources, client_ip=effective_ip)
    if len(source_identities) > conf.max_active_sources_per_user:
        raise SourceQuotaExceededError(
            max_active=conf.max_active_sources_per_user,
            active_count=len(source_identities),
        )
    unique_interests = _normalize_unique_interests(interests)

    # Вызываем introspection до первой записи, чтобы на SQLite StaticPool не откатить tx.
    has_health = _has_health_columns(session) if source_identities else False

    guest_user = User(
        email=None,
        password_hash=None,
        is_guest=True,
        last_active_at=current_time,
        guest_client_key_hash=client_key_hash,
        created_at=current_time,
    )
    session.add(guest_user)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        return _recover_guest_after_integrity_error(
            session, client_key_hash, settings=conf, now=current_time, original_error=exc
        )

    for identity in source_identities:
        source = _get_or_create_source(session, identity, has_health=has_health)
        session.add(
            UserSource(
                user_id=guest_user.id,
                source_id=source.id,
                enabled=True,
                created_at=current_time,
            )
        )

    for text in unique_interests:
        session.add(
            UserInterest(
                user_id=guest_user.id,
                text=text,
                created_at=current_time,
            )
        )

    sources_total = len(source_identities)
    if sources_total == 0:
        run_row = UserInitialRun(
            user_id=guest_user.id,
            status="skipped",
            generation=1,
            manual_retry_count=0,
            lock_retry_count=0,
            sources_total=0,
            sources_processed=0,
            sources_failed=0,
            items_collected=0,
            items_analyzed=0,
            items_reused=0,
            reason_code="no_active_sources",
            task_id=None,
            queued_at=None,
            started_at=None,
            completed_at=current_time,
            created_at=current_time,
            updated_at=current_time,
        )
    else:
        run_row = UserInitialRun(
            user_id=guest_user.id,
            status="queued",
            generation=1,
            manual_retry_count=0,
            lock_retry_count=0,
            sources_total=sources_total,
            sources_processed=0,
            sources_failed=0,
            items_collected=0,
            items_analyzed=0,
            items_reused=0,
            reason_code=None,
            task_id=None,
            queued_at=current_time,
            started_at=None,
            completed_at=None,
            created_at=current_time,
            updated_at=current_time,
        )
    session.add(run_row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        return _recover_guest_after_integrity_error(
            session, client_key_hash, settings=conf, now=current_time, original_error=exc
        )

    guest_user_id = guest_user.id
    if sources_total == 0:
        session.refresh(run_row)
        return GuestOnboardingActionResult(
            user_id=guest_user_id,
            is_guest=True,
            response=_build_status_response(run_row, settings=conf),
            enqueued=False,
            issue_cookie=True,
            replayed=False,
        )

    action = _dispatch_committed_run(
        session,
        user_id=guest_user_id,
        generation=1,
        settings=conf,
        dispatcher=dispatcher or default_task_dispatcher,
        now=now,
    )
    return GuestOnboardingActionResult(
        user_id=guest_user_id,
        is_guest=True,
        response=action.response,
        enqueued=action.enqueued,
        issue_cookie=True,
        replayed=False,
    )


def _find_user_by_guest_client_key_hash(session: Session, client_key_hash: str) -> User | None:
    return session.scalar(
        select(User).where(User.guest_client_key_hash == client_key_hash)
    )


def _handle_client_key_replay(
    session: Session,
    existing_guest: User,
    *,
    settings: Settings,
    now: datetime,
) -> GuestOnboardingActionResult:
    created_at = _normalize_utc_naive(existing_guest.created_at)
    within_window = (now - created_at) <= timedelta(seconds=GUEST_CLIENT_KEY_REPLAY_WINDOW_SECONDS)
    if existing_guest.is_guest and within_window:
        guest_id = existing_guest.id
        return GuestOnboardingActionResult(
            user_id=guest_id,
            is_guest=True,
            response=get_initial_run_status(session, guest_id, settings=settings, now=now),
            enqueued=False,
            issue_cookie=True,
            replayed=True,
        )
    if session.in_transaction():
        session.rollback()
    raise GuestOnboardingConflictError(
        "Сессия уже создана. Войдите в аккаунт или начните настройку заново."
    )


def _recover_guest_after_integrity_error(
    session: Session,
    client_key_hash: str,
    *,
    settings: Settings,
    now: datetime,
    original_error: IntegrityError,
) -> GuestOnboardingActionResult:
    existing_guest = _find_user_by_guest_client_key_hash(session, client_key_hash)
    if existing_guest is None:
        raise original_error
    return _handle_client_key_replay(session, existing_guest, settings=settings, now=now)


def _verify_and_deduplicate_sources(
    sources: Sequence[SourceAttachRequest],
    *,
    client_ip: str,
) -> list[_SourceIdentity]:
    actor = GuestIP(client_ip)
    identities: list[_SourceIdentity] = []
    seen: set[tuple[str, str]] = set()
    for item in sources:
        parsed = parse_source_input(item.url, expected_platform=item.type)
        resolved = verify_and_resolve_source(parsed, actor=actor)
        identity = _identity_from_resolved(resolved, custom_name=item.name)
        dedup_key = _source_dedup_key(identity)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        identities.append(identity)
    return identities


def _source_dedup_key(identity: _SourceIdentity) -> tuple[str, str]:
    if identity.external_id is not None and identity.type in _EXTERNAL_ID_TYPES:
        return (identity.type.value, f"ext:{identity.external_id}")
    return (identity.type.value, f"url:{identity.canonical_url}")


def _normalize_unique_interests(interests: Sequence[InterestCreateRequest]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for item in interests:
        cleaned = normalize_interest_text(item.text)
        folded = cleaned.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        unique.append(cleaned)
    return unique


def retry_initial_run(
    session: Session,
    user_id: int,
    *,
    settings: Settings | None = None,
    dispatcher: TaskDispatcher | None = None,
    before_mutate: Callable[[], None] | None = None,
    now: datetime | None = None,
) -> InitialRunActionResult:
    """Выполняет ограниченный ручной повтор упавшего первичного запуска."""
    conf = settings or get_settings()
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()

    _lock_user(session, user_id)
    row = _load_run(session, user_id, for_update=True)
    if row is None:
        session.rollback()
        raise InitialRunRetryConflictError("Повторный запуск недоступен для текущего статуса")

    if _is_stale(row, settings=conf, now=current_time):
        row = _expire_if_stale(session, row, settings=conf, now=current_time)
        # После коммита таймаута заново блокируем строку пользователя, чтобы два
        # конкурентных повтора не стартовали одновременно.
        _lock_user(session, user_id)
        row = _load_run(session, user_id, for_update=True)
        if row is None:
            session.rollback()
            raise InitialRunRetryConflictError("Повторный запуск недоступен для текущего статуса")

    max_retries = conf.onboarding_initial_run_max_manual_retries
    if row.status != "failed" or row.manual_retry_count >= max_retries:
        conflict_detail = _retry_conflict_detail(row, max_retries)
        session.rollback()
        raise InitialRunRetryConflictError(conflict_detail)

    sources_total = _count_active_sources(session, user_id)
    if sources_total == 0:
        updated = session.execute(
            update(UserInitialRun)
            .where(
                UserInitialRun.user_id == user_id,
                UserInitialRun.generation == row.generation,
                UserInitialRun.status == "failed",
            )
            .values(
                status="skipped",
                reason_code="no_active_sources",
                sources_total=0,
                task_id=None,
                completed_at=current_time,
                updated_at=current_time,
            )
        )
        if not updated.rowcount:
            session.rollback()
            refreshed = _load_run(session, user_id, for_update=False)
            raise InitialRunRetryConflictError(
                _retry_conflict_detail(refreshed, conf.onboarding_initial_run_max_manual_retries)
            )
        session.commit()
        refreshed = _load_run(session, user_id, for_update=False)
        return InitialRunActionResult(
            response=_build_status_response(refreshed, settings=conf),
            enqueued=False,
        )

    if before_mutate is not None:
        try:
            before_mutate()
        except Exception:
            session.rollback()
            raise

    next_generation = row.generation + 1
    next_manual_retry = row.manual_retry_count + 1
    updated = session.execute(
        update(UserInitialRun)
        .where(
            UserInitialRun.user_id == user_id,
            UserInitialRun.generation == row.generation,
            UserInitialRun.status == "failed",
            UserInitialRun.manual_retry_count < conf.onboarding_initial_run_max_manual_retries,
        )
        .values(
            status="queued",
            generation=next_generation,
            manual_retry_count=next_manual_retry,
            lock_retry_count=0,
            sources_total=sources_total,
            sources_processed=0,
            sources_failed=0,
            items_collected=0,
            items_analyzed=0,
            items_reused=0,
            reason_code=None,
            task_id=None,
            queued_at=current_time,
            started_at=None,
            completed_at=None,
            updated_at=current_time,
        )
    )
    if not updated.rowcount:
        session.rollback()
        refreshed = _load_run(session, user_id, for_update=False)
        raise InitialRunRetryConflictError(
            _retry_conflict_detail(refreshed, conf.onboarding_initial_run_max_manual_retries)
        )
    session.commit()

    return _dispatch_committed_run(
        session,
        user_id=user_id,
        generation=next_generation,
        settings=conf,
        dispatcher=dispatcher or default_task_dispatcher,
        now=now,
    )


def claim_running_generation(
    session: Session,
    user_id: int,
    generation: int,
    *,
    sources_total: int | None = None,
    task_id: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Атомарно переводит активное поколение из queued в running.

    Возвращает False, если строка отсутствует, уже завершена или вытеснена новым generation.
    """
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
        values["task_id"] = task_id

    result = session.execute(
        update(UserInitialRun)
        .where(
            UserInitialRun.user_id == user_id,
            UserInitialRun.generation == generation,
            UserInitialRun.status == "queued",
        )
        .values(**values)
    )
    session.commit()
    return bool(result.rowcount)


def touch_heartbeat(
    session: Session,
    user_id: int,
    generation: int,
    *,
    sources_total: int | None = None,
    sources_processed: int | None = None,
    sources_failed: int | None = None,
    items_collected: int | None = None,
    items_analyzed: int | None = None,
    items_reused: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Обновляет heartbeat и счётчики для текущего running-поколения."""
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
    )
    result = session.execute(
        update(UserInitialRun)
        .where(
            UserInitialRun.user_id == user_id,
            UserInitialRun.generation == generation,
            UserInitialRun.status == "running",
        )
        .values(**values)
    )
    session.commit()
    return bool(result.rowcount)


def record_lock_retry(
    session: Session,
    user_id: int,
    generation: int,
    *,
    task_id: str | None = None,
    now: datetime | None = None,
) -> int | None:
    """Фиксирует ожидание общей блокировки пайплайна и возвращает новый lock_retry_count.

    Возвращает None, если поколение больше не находится в статусе queued.
    """
    current_time = _normalize_utc_naive(now) if now is not None else _utc_now()
    values: dict[str, object] = {
        "reason_code": "waiting_for_lock",
        "lock_retry_count": UserInitialRun.lock_retry_count + 1,
        "updated_at": current_time,
    }
    if task_id is not None:
        values["task_id"] = task_id

    result = session.execute(
        update(UserInitialRun)
        .where(
            UserInitialRun.user_id == user_id,
            UserInitialRun.generation == generation,
            UserInitialRun.status == "queued",
        )
        .values(**values)
    )
    if not result.rowcount:
        session.rollback()
        return None
    session.commit()
    return session.scalar(
        select(UserInitialRun.lock_retry_count).where(
            UserInitialRun.user_id == user_id,
            UserInitialRun.generation == generation,
        )
    )


def finalize_initial_run(
    session: Session,
    user_id: int,
    generation: int,
    *,
    status: TerminalInitialRunStatus,
    reason_code: InitialRunReasonCode | None = None,
    sources_total: int | None = None,
    sources_processed: int | None = None,
    sources_failed: int | None = None,
    items_collected: int | None = None,
    items_analyzed: int | None = None,
    items_reused: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Фиксирует терминальный статус активного поколения (без перезаписи готовых итогов)."""
    if status not in TERMINAL_INITIAL_RUN_STATUSES:
        raise ValueError(f"Недопустимый терминальный статус: {status}")
    if reason_code is not None and reason_code not in ALLOWED_REASON_CODES:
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
    )
    result = session.execute(
        update(UserInitialRun)
        .where(
            UserInitialRun.user_id == user_id,
            UserInitialRun.generation == generation,
            UserInitialRun.status.in_(tuple(ACTIVE_INITIAL_RUN_STATUSES)),
        )
        .values(**values)
    )
    session.commit()
    return bool(result.rowcount)


def _dispatch_committed_run(
    session: Session,
    *,
    user_id: int,
    generation: int,
    settings: Settings,
    dispatcher: TaskDispatcher,
    now: datetime | None,
) -> InitialRunActionResult:
    """Отправляет уже зафиксированную задачу в брокер вне транзакции БД."""
    try:
        task_id = dispatcher(user_id, generation)
    except Exception as exc:
        logger.warning(
            "Не удалось поставить первичный запуск в очередь: user_id=%s generation=%s error=%s",
            user_id,
            generation,
            type(exc).__name__,
        )
        fail_time = _normalize_utc_naive(now) if now is not None else _utc_now()
        session.execute(
            update(UserInitialRun)
            .where(
                UserInitialRun.user_id == user_id,
                UserInitialRun.generation == generation,
                UserInitialRun.status == "queued",
            )
            .values(
                status="failed",
                reason_code="dispatch_failed",
                completed_at=fail_time,
                updated_at=fail_time,
            )
        )
        session.commit()
        refreshed = _load_run(session, user_id, for_update=False)
        return InitialRunActionResult(
            response=_build_status_response(refreshed, settings=settings),
            enqueued=False,
        )

    if task_id:
        session.execute(
            update(UserInitialRun)
            .where(
                UserInitialRun.user_id == user_id,
                UserInitialRun.generation == generation,
                UserInitialRun.task_id.is_(None),
            )
            .values(task_id=task_id[:128])
        )
        session.commit()

    refreshed = _load_run(session, user_id, for_update=False)
    return InitialRunActionResult(
        response=_build_status_response(refreshed, settings=settings),
        enqueued=True,
    )


def _recover_after_integrity_error(
    session: Session,
    user_id: int,
    *,
    settings: Settings,
    now: datetime,
) -> InitialRunActionResult:
    existing = _load_run(session, user_id, for_update=False)
    if existing is not None:
        existing = _expire_if_stale(session, existing, settings=settings, now=now)
    return InitialRunActionResult(
        response=_build_status_response(existing, settings=settings),
        enqueued=False,
    )


def _response_releasing_lock_if_fresh(
    session: Session,
    row: UserInitialRun,
    *,
    settings: Settings,
    now: datetime,
) -> InitialRunStatusResponse:
    if _is_stale(row, settings=settings, now=now):
        row = _expire_if_stale(session, row, settings=settings, now=now)
        return _build_status_response(row, settings=settings)
    response = _build_status_response(row, settings=settings)
    session.rollback()
    return response


def _is_stale(row: UserInitialRun, *, settings: Settings, now: datetime) -> bool:
    if row.status == "queued":
        timeout = settings.onboarding_initial_run_queued_timeout_seconds
    elif row.status == "running":
        timeout = settings.onboarding_initial_run_running_timeout_seconds
    else:
        return False
    updated_at = _normalize_utc_naive(row.updated_at)
    return (now - updated_at) > timedelta(seconds=timeout)


def _expire_if_stale(
    session: Session,
    row: UserInitialRun,
    *,
    settings: Settings,
    now: datetime,
) -> UserInitialRun:
    if row.status == "queued":
        timeout = settings.onboarding_initial_run_queued_timeout_seconds
    elif row.status == "running":
        timeout = settings.onboarding_initial_run_running_timeout_seconds
    else:
        return row

    cutoff = now - timedelta(seconds=timeout)
    if _normalize_utc_naive(row.updated_at) >= cutoff:
        return row

    result = session.execute(
        update(UserInitialRun)
        .where(
            UserInitialRun.id == row.id,
            UserInitialRun.generation == row.generation,
            UserInitialRun.status == row.status,
            UserInitialRun.updated_at < cutoff,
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
    else:
        session.rollback()
    refreshed = session.get(UserInitialRun, row.id)
    return refreshed if refreshed is not None else row


def _retry_conflict_detail(row: UserInitialRun | None, max_manual_retries: int) -> str:
    if row is None or row.status == "skipped":
        return "Повторный запуск недоступен для текущего статуса"
    if row.status in ("completed", "completed_with_warnings"):
        return "Первичная синхронизация уже завершена"
    if row.status in ACTIVE_INITIAL_RUN_STATUSES:
        return "Первичная синхронизация уже выполняется"
    if row.status == "failed" and row.manual_retry_count >= max_manual_retries:
        return "Исчерпан лимит повторных попыток первичной синхронизации"
    return "Повторный запуск недоступен для текущего статуса"


def _build_status_response(
    row: UserInitialRun | None,
    *,
    settings: Settings,
) -> InitialRunStatusResponse:
    max_retries = settings.onboarding_initial_run_max_manual_retries
    if row is None:
        return InitialRunStatusResponse(
            status="not_started",
            is_active=False,
            generation=0,
            sources_total=0,
            sources_processed=0,
            sources_failed=0,
            items_collected=0,
            items_analyzed=0,
            items_reused=0,
            reason_code=None,
            message=None,
            can_retry=False,
            manual_retries_used=0,
            manual_retries_remaining=max_retries,
            queued_at=None,
            started_at=None,
            completed_at=None,
            updated_at=None,
        )

    status = cast(InitialRunStatus, row.status)
    reason_code = _normalize_reason_code(row.reason_code)
    manual_used = row.manual_retry_count
    manual_remaining = max(0, max_retries - manual_used)
    return InitialRunStatusResponse(
        status=status,
        is_active=status in ACTIVE_INITIAL_RUN_STATUSES,
        generation=row.generation,
        sources_total=row.sources_total,
        sources_processed=row.sources_processed,
        sources_failed=row.sources_failed,
        items_collected=row.items_collected,
        items_analyzed=row.items_analyzed,
        items_reused=row.items_reused,
        reason_code=reason_code,
        message=resolve_initial_run_message(status, reason_code),
        can_retry=status == "failed" and manual_used < max_retries,
        manual_retries_used=manual_used,
        manual_retries_remaining=manual_remaining,
        queued_at=row.queued_at,
        started_at=row.started_at,
        completed_at=row.completed_at,
        updated_at=row.updated_at,
    )


def _normalize_reason_code(raw: str | None) -> InitialRunReasonCode | None:
    if raw is None or raw not in ALLOWED_REASON_CODES:
        return None
    return cast(InitialRunReasonCode, raw)


def _apply_counters(
    values: dict[str, object],
    *,
    sources_total: int | None,
    sources_processed: int | None,
    sources_failed: int | None,
    items_collected: int | None,
    items_analyzed: int | None,
    items_reused: int | None,
) -> None:
    for key, val in (
        ("sources_total", sources_total),
        ("sources_processed", sources_processed),
        ("sources_failed", sources_failed),
        ("items_collected", items_collected),
        ("items_analyzed", items_analyzed),
        ("items_reused", items_reused),
    ):
        if val is not None:
            values[key] = val


def _lock_user(session: Session, user_id: int) -> None:
    session.execute(select(User.id).where(User.id == user_id).with_for_update())


def _load_run(
    session: Session,
    user_id: int,
    *,
    for_update: bool,
) -> UserInitialRun | None:
    stmt = select(UserInitialRun).where(UserInitialRun.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    return session.scalar(stmt)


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
