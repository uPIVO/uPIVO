"""Pydantic-схемы и словарь безопасных сообщений ручного обновления ленты."""

from datetime import UTC, datetime
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

ManualRunStatus = Literal[
    "queued",
    "running",
    "completed",
    "completed_with_warnings",
    "failed",
]

ManualRunReasonCode = Literal[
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

ManualRunBlockReason = Literal[
    "active_run",
    "no_active_sources",
    "daily_limit",
    "cooldown",
]

ManualRunActiveSource = Literal["manual", "onboarding"]

TerminalManualRunStatus = Literal[
    "completed",
    "completed_with_warnings",
    "failed",
]

ALLOWED_MANUAL_RUN_REASON_CODES: frozenset[str] = frozenset(get_args(ManualRunReasonCode))
ACTIVE_MANUAL_RUN_STATUSES: frozenset[str] = frozenset({"queued", "running"})
COOLDOWN_MANUAL_RUN_STATUSES: frozenset[str] = frozenset(
    {"completed", "completed_with_warnings"}
)
TERMINAL_MANUAL_RUN_STATUSES: frozenset[str] = COOLDOWN_MANUAL_RUN_STATUSES | {"failed"}

_MANUAL_RUN_MESSAGES: dict[tuple[ManualRunStatus, ManualRunReasonCode | None], str] = {
    ("queued", None): "Ставим обновление ленты в очередь — скоро проверим ваши источники.",
    ("queued", "waiting_for_lock"): (
        "Сейчас выполняется другое обновление — ваша лента начнёт обновляться сразу после него."
    ),
    ("running", None): "Собираем свежие публикации и обновляем выжимки по вашим источникам.",
    ("completed_with_warnings", "partial_source_failure"): (
        "Материалы из доступных источников уже в ленте, но часть источников не удалось обновить."
    ),
    ("completed_with_warnings", "partial_ai_failure"): (
        "Часть материалов уже в ленте, но для некоторых публикаций не удалось подготовить выжимку."
    ),
    ("completed_with_warnings", "partial_enrichment_failure"): (
        "Основные материалы уже в ленте, но часть дополнительных оценок и мнений "
        "не удалось обновить."
    ),
    ("failed", "no_active_sources"): (
        "Нет активных источников для обновления. Добавьте или включите хотя бы один источник."
    ),
    ("failed", "all_sources_failed"): (
        "Не удалось получить публикации ни из одного подключённого источника. Попробуйте ещё раз."
    ),
    ("failed", "ai_provider_failed"): (
        "Не удалось обработать собранные публикации. Попробуйте обновить ленту снова."
    ),
    ("failed", "lock_busy_exhausted"): (
        "Сервис был занят другим обновлением, и запуск не успел начаться. Попробуйте ещё раз."
    ),
    ("failed", "lock_lost"): (
        "Обновление прервалось во время выполнения. Попробуйте запустить его снова."
    ),
    ("failed", "stalled_timeout"): (
        "Обновление заняло слишком много времени и было остановлено. Попробуйте ещё раз."
    ),
    ("failed", "dispatch_failed"): (
        "Не удалось поставить обновление в очередь. Попробуйте ещё раз."
    ),
    ("failed", "internal_error"): (
        "Во время обновления ленты произошла ошибка. Попробуйте ещё раз."
    ),
}

_COMPLETED_WITH_UPDATES_MESSAGE = "Лента обновлена — свежие материалы уже доступны."
_COMPLETED_WITHOUT_UPDATES_MESSAGE = "Новых публикаций в ваших источниках пока нет."

_FALLBACK_MESSAGES: dict[ManualRunStatus, str] = {
    "queued": _MANUAL_RUN_MESSAGES[("queued", None)],
    "running": _MANUAL_RUN_MESSAGES[("running", None)],
    "completed": _COMPLETED_WITHOUT_UPDATES_MESSAGE,
    "completed_with_warnings": (
        "Часть данных обновить не удалось, но доступные материалы уже в ленте."
    ),
    "failed": _MANUAL_RUN_MESSAGES[("failed", "internal_error")],
}

_BLOCK_DETAIL_MESSAGES: dict[ManualRunBlockReason, str] = {
    "active_run": "Обновление ленты уже выполняется.",
    "no_active_sources": "Добавьте или включите хотя бы один источник, чтобы обновить ленту.",
    "daily_limit": (
        "Достигнут дневной лимит обновлений ленты. Новые запуски станут доступны после 00:00 UTC."
    ),
    "cooldown": "Лента недавно обновлялась. Повторный запуск будет доступен позже.",
}
_ONBOARDING_ACTIVE_DETAIL = (
    "Первичная синхронизация ещё выполняется. Дождитесь её завершения."
)


def resolve_manual_run_message(
    status: ManualRunStatus,
    reason_code: ManualRunReasonCode | None,
    *,
    has_updates: bool = False,
) -> str:
    """Возвращает канонический безопасный русский текст статуса без технических деталей."""
    if status == "completed":
        if has_updates:
            return _COMPLETED_WITH_UPDATES_MESSAGE
        return _COMPLETED_WITHOUT_UPDATES_MESSAGE
    message = _MANUAL_RUN_MESSAGES.get((status, reason_code))
    if message is not None:
        return message
    return _FALLBACK_MESSAGES[status]


def resolve_manual_run_block_detail(
    block_reason: ManualRunBlockReason,
    *,
    active_run_source: ManualRunActiveSource | None = None,
) -> str:
    """Возвращает каноническое русское описание причины блокировки 409/429."""
    if block_reason == "active_run" and active_run_source == "onboarding":
        return _ONBOARDING_ACTIVE_DETAIL
    return _BLOCK_DETAIL_MESSAGES[block_reason]


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class ManualRunSummary(BaseModel):
    """Публичная сводка последнего ручного запуска (без внутреннего task_id)."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(ge=1)
    status: ManualRunStatus
    is_active: bool
    has_updates: bool
    sources_total: int = Field(ge=0)
    sources_processed: int = Field(ge=0)
    sources_failed: int = Field(ge=0)
    items_collected: int = Field(ge=0)
    items_analyzed: int = Field(ge=0)
    items_reused: int = Field(ge=0)
    scores_updated: int = Field(ge=0)
    reason_code: ManualRunReasonCode | None = None
    message: str
    queued_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime

    @field_validator("queued_at", "started_at", "completed_at", "updated_at", mode="after")
    @classmethod
    def _ensure_utc_fields(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)


class ManualRunStatusResponse(BaseModel):
    """Публичный ответ GET/POST /api/pipeline/manual-run."""

    model_config = ConfigDict(extra="forbid")

    can_run: bool
    block_reason: ManualRunBlockReason | None = None
    active_run_source: ManualRunActiveSource | None = None
    cooldown_seconds: int = Field(ge=0)
    cooldown_until: datetime | None = None
    cooldown_remaining_seconds: int = Field(ge=0)
    daily_runs_used: int = Field(ge=0)
    daily_runs_limit: int = Field(ge=1)
    daily_runs_remaining: int = Field(ge=0)
    daily_quota_resets_at: datetime | None = None
    last_run: ManualRunSummary | None = None

    @field_validator("cooldown_until", "daily_quota_resets_at", mode="after")
    @classmethod
    def _ensure_utc_fields(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)


class ManualRunErrorPayload(BaseModel):
    """Структурированное тело ошибки 409/429 для ручного обновления ленты."""

    model_config = ConfigDict(extra="forbid")

    detail: str
    code: ManualRunBlockReason
    block_reason: ManualRunBlockReason
    active_run_source: ManualRunActiveSource | None = None
    retry_after_seconds: int | None = Field(default=None, ge=0)
    cooldown_until: datetime | None = None
    daily_runs_used: int = Field(ge=0)
    daily_runs_limit: int = Field(ge=1)
    daily_runs_remaining: int = Field(ge=0)
    daily_quota_resets_at: datetime | None = None

    @field_validator("cooldown_until", "daily_quota_resets_at", mode="after")
    @classmethod
    def _ensure_utc_fields(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)
