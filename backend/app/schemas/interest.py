"""Схемы API интересов пользователя.

Авторизация не входит в этот API: в пути передаётся существующий `users.id`.
Интерес — один свободный непустой текст, без отдельного названия и описания.
"""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

InterestsRecalculationStatus = Literal[
    "idle",
    "queued",
    "running",
    "completed",
    "completed_with_warnings",
    "failed",
    "rate_limited",
]


class _InterestTextRequest(BaseModel):
    text: str = Field(min_length=1)

    @field_validator("text", mode="before")
    @classmethod
    def require_nonblank_text(cls, value: Any) -> Any:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Текст интереса должен быть непустым.")
        return value


class InterestCreateRequest(_InterestTextRequest):
    pass


class InterestUpdateRequest(_InterestTextRequest):
    pass


class InterestReplaceRequest(BaseModel):
    """Пакетная замена списка интересов пользователя."""

    interests: list[InterestCreateRequest] = Field(default_factory=list, max_length=50)


class InterestResponse(BaseModel):
    id: int
    user_id: int
    text: str
    created_at: datetime
    updated_at: datetime | None


class InterestsRecalculationStatusResponse(BaseModel):
    """Статус фонового пересчёта релевантности ленты после изменения интересов."""

    status: InterestsRecalculationStatus
    generation: int = Field(default=0, ge=0)
    total_units: int = Field(default=0, ge=0)
    processed_units: int = Field(default=0, ge=0)
    failed_units: int = Field(default=0, ge=0)
    retry_after_seconds: int | None = None
    message: str | None = None
    updated_at: datetime

    @field_validator("updated_at", mode="after")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class InterestReplaceResponse(BaseModel):
    """Ответ пакетного сохранения интересов со статусом пересчёта ленты."""

    interests: list[InterestResponse]
    recalculation: InterestsRecalculationStatusResponse
