"""Pydantic v2 схемы обнаружения источников, импорта папок Telegram и квоты."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import SourceType
from app.schemas.catalog import SourceLinkResponse

CatalogCategorySlug = Literal[
    "it_ai",
    "dev",
    "business",
    "design",
    "science",
    "news",
    "gaming_tech",
]


class ImportCandidate(BaseModel):
    """Единый контракт кандидата на подключение источника (Фазы 1 и 2)."""

    platform: SourceType
    external_id: str = Field(min_length=1, max_length=255)
    canonical_url: str = Field(min_length=1, max_length=512)
    title: str = Field(min_length=1, max_length=255)
    subtitle: str | None = Field(default=None, max_length=255)
    avatar_url: str | None = Field(default=None, max_length=1024)
    subscribers_count: int | None = Field(default=None, ge=0)
    category: str | None = Field(default=None, max_length=64)
    already_added: bool = False
    existing_source_id: int | None = None
    candidate_token: str = Field(min_length=1)


class SourceCatalogCategory(BaseModel):
    """Описание категории стартового набора."""

    slug: CatalogCategorySlug
    title: str


class SourceCatalogResponse(BaseModel):
    """Ответ каталога стартовых источников для платформы."""

    platform: SourceType
    categories: list[SourceCatalogCategory]
    items: list[ImportCandidate]


class SourceSearchResponse(BaseModel):
    """Ответ поиска источников на выбранной платформе."""

    platform: SourceType
    query: str
    items: list[ImportCandidate]
    degraded: bool = False
    message: str | None = None


class TelegramFolderRequest(BaseModel):
    """Запрос на импорт публичных каналов из расшаренной папки Telegram."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=512)


class TelegramFolderResponse(BaseModel):
    """Результат разбора расшаренной папки Telegram."""

    folder_title: str
    candidates: list[ImportCandidate]
    skipped_non_channel_count: int = Field(ge=0)


class SourceQuotaResponse(BaseModel):
    """Текущее состояние глобальной квоты активных источников пользователя."""

    active_count: int = Field(ge=0)
    max_active: int = Field(gt=0)
    remaining: int = Field(ge=0)


class SourceBatchSyncRequest(BaseModel):
    """Запрос атомарной синхронизации (отключение + подключение) источников."""

    model_config = ConfigDict(extra="forbid")

    attach_tokens: list[str] = Field(default_factory=list, max_length=20)
    detach_source_ids: list[int] = Field(default_factory=list, max_length=50)


class SourceBatchSyncResponse(BaseModel):
    """Результат атомарной пакетной синхронизации источников."""

    attached: list[SourceLinkResponse]
    detached_ids: list[int]
    skipped_existing: int = Field(ge=0)
    active_count: int = Field(ge=0)
    max_active: int = Field(gt=0)
