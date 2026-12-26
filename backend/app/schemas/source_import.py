"""Pydantic v2 схемы эфемерного импорта подписок (013-account-subscription-import)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import SourceType
from app.schemas.source_discovery import ImportCandidate

OAuthImportPlatform = Literal["youtube", "reddit"]
AllowedReturnTo = Literal["/onboarding/sources", "/sources"]


class SourceImportCapabilities(BaseModel):
    """Доступность провайдеров эфемерного импорта в текущем окружении."""

    youtube_oauth: bool
    reddit_oauth: bool
    telegram_mtproto: bool


class OAuthStartRequest(BaseModel):
    """Запрос начала OAuth2-авторизации для импорта подписок."""

    model_config = ConfigDict(extra="forbid")

    return_to: AllowedReturnTo


class OAuthStartResponse(BaseModel):
    """URL согласия провайдера для редиректа пользователя."""

    authorize_url: str


class OAuthCompleteRequest(BaseModel):
    """Запрос завершения OAuth2-импорта после редиректа на SPA callback."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=2048)
    state: str = Field(min_length=16, max_length=256)


class OAuthCompleteResponse(BaseModel):
    """Идентификатор временной Redis-сессии с кандидатами и путь возврата."""

    import_session_id: str
    return_to: AllowedReturnTo


class TelegramImportStartRequest(BaseModel):
    """Запрос отправки одноразового кода входа Telegram."""

    model_config = ConfigDict(extra="forbid")

    phone: str = Field(min_length=5, max_length=32)


class TelegramImportStartResponse(BaseModel):
    """Идентификатор зашифрованного handshake-состояния в Redis."""

    handshake_id: str


class TelegramImportVerifyCodeRequest(BaseModel):
    """Запрос подтверждения кода входа Telegram."""

    model_config = ConfigDict(extra="forbid")

    handshake_id: str = Field(min_length=16, max_length=128)
    phone: str = Field(min_length=5, max_length=32)
    code: str = Field(min_length=3, max_length=16)


class TelegramImportVerifyPasswordRequest(BaseModel):
    """Запрос подтверждения 2FA облачного пароля Telegram."""

    model_config = ConfigDict(extra="forbid")

    handshake_id: str = Field(min_length=16, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class TelegramImportCancelRequest(BaseModel):
    """Запрос немедленного удаления временного Telegram handshake из Redis."""

    model_config = ConfigDict(extra="forbid")

    handshake_id: str = Field(min_length=16, max_length=128)


class TelegramImportVerifyResponse(BaseModel):
    """Результат проверки кода или 2FA пароля Telegram."""

    status: Literal["completed", "password_required"]
    import_session_id: str | None = None
    channels_count: int | None = Field(default=None, ge=0)
    skipped_non_channel_count: int | None = Field(default=None, ge=0)
    password_hint: str | None = None
    session_logged_out: bool | None = None


class ImportSessionResponse(BaseModel):
    """Нормализованный список кандидатов из временной Redis-сессии."""

    platform: SourceType
    candidates: list[ImportCandidate]
    skipped_count: int = Field(default=0, ge=0)
    expires_in_seconds: int = Field(ge=0)
    truncated: bool = False
