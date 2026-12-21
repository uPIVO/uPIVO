"""Pydantic-схемы и словарь безопасных сообщений первичного запуска онбординга."""

from datetime import UTC, datetime
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

InitialRunStatus = Literal[
    "not_started",
    "queued",
    "running",
    "completed",
    "completed_with_warnings",
    "skipped",
    "failed",
]

InitialRunReasonCode = Literal[
    "no_active_sources",
    "waiting_for_lock",
    "partial_source_failure",
    "partial_ai_failure",
    "partial_enrichment_failure",
    "all_sources_failed",
    "ai_provider_failed",
    "lock_busy_exhausted",
    "lock_lost",
    "stalled_timeout",
    "dispatch_failed",
    "internal_error",
]

TerminalInitialRunStatus = Literal[
    "completed",
    "completed_with_warnings",
    "skipped",
    "failed",
]

ALLOWED_REASON_CODES: frozenset[str] = frozenset(get_args(InitialRunReasonCode))
ACTIVE_INITIAL_RUN_STATUSES: frozenset[str] = frozenset({"queued", "running"})
LOCKED_TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"completed", "completed_with_warnings", "skipped"}
)
TERMINAL_INITIAL_RUN_STATUSES: frozenset[str] = LOCKED_TERMINAL_STATUSES | {"failed"}

_INITIAL_RUN_MESSAGES: dict[tuple[InitialRunStatus, InitialRunReasonCode | None], str | None] = {
    ("not_started", None): None,
    ("skipped", "no_active_sources"): None,
    ("queued", None): (
        "Ставим первичную синхронизацию в очередь — скоро в ленте появятся материалы."
    ),
    ("queued", "waiting_for_lock"): (
        "Сейчас выполняется другое обновление — ваша синхронизация начнётся сразу после него."
    ),
    ("running", None): (
        "Собираем свежие публикации и готовим короткие выжимки по вашим источникам."
    ),
    ("completed", None): (
        "Первичная синхронизация завершена — лента обновлена по вашим источникам."
    ),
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
    ("failed", "all_sources_failed"): (
        "Не удалось получить публикации ни из одного подключённого источника."
    ),
    ("failed", "ai_provider_failed"): (
        "Не удалось обработать собранные публикации. Попробуйте запустить синхронизацию снова."
    ),
    ("failed", "lock_busy_exhausted"): (
        "Сервис был занят другим обновлением, и синхронизация не успела запуститься."
    ),
    ("failed", "lock_lost"): (
        "Синхронизация прервалась во время выполнения. Попробуйте запустить её снова."
    ),
    ("failed", "stalled_timeout"): (
        "Синхронизация заняла слишком много времени и была остановлена."
    ),
    ("failed", "dispatch_failed"): (
        "Не удалось поставить синхронизацию в очередь. Попробуйте ещё раз."
    ),
    ("failed", "internal_error"): (
        "Во время первичной синхронизации произошла ошибка. Попробуйте ещё раз."
    ),
}

_FALLBACK_MESSAGES: dict[InitialRunStatus, str | None] = {
    "not_started": None,
    "skipped": None,
    "queued": _INITIAL_RUN_MESSAGES[("queued", None)],
    "running": _INITIAL_RUN_MESSAGES[("running", None)],
    "completed": _INITIAL_RUN_MESSAGES[("completed", None)],
    "completed_with_warnings": (
        "Часть данных обновить не удалось, но доступные материалы уже в ленте."
    ),
    "failed": _INITIAL_RUN_MESSAGES[("failed", "internal_error")],
}


def resolve_initial_run_message(
    status: InitialRunStatus,
    reason_code: InitialRunReasonCode | None,
) -> str | None:
    """Возвращает безопасный русский текст статуса без внутренних деталей ошибок."""
    if status in ("not_started", "skipped"):
        return None
    if (status, reason_code) in _INITIAL_RUN_MESSAGES:
        return _INITIAL_RUN_MESSAGES[(status, reason_code)]
    return _FALLBACK_MESSAGES[status]


class InitialRunStatusResponse(BaseModel):
    """Публичный статус однократного первичного запуска (без внутреннего task_id)."""

    model_config = ConfigDict(extra="forbid")

    status: InitialRunStatus
    is_active: bool
    generation: int = Field(ge=0)
    sources_total: int = Field(ge=0)
    sources_processed: int = Field(ge=0)
    sources_failed: int = Field(ge=0)
    items_collected: int = Field(ge=0)
    items_analyzed: int = Field(ge=0)
    items_reused: int = Field(ge=0)
    reason_code: InitialRunReasonCode | None = None
    message: str | None = None
    can_retry: bool
    manual_retries_used: int = Field(ge=0)
    manual_retries_remaining: int = Field(ge=0)
    queued_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None

    @field_validator("queued_at", "started_at", "completed_at", "updated_at", mode="after")
    @classmethod
    def _ensure_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
