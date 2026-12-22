from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import SourceType


class SourceBrief(BaseModel):
    id: int
    name: str
    type: SourceType

    model_config = ConfigDict(from_attributes=True)


class FeedItemImageSchema(BaseModel):
    id: int
    url: str = Field(description="Публичный URL изображения в управляемом хранилище")
    mime_type: str
    width: int | None = None
    height: int | None = None
    is_primary: bool = False
    position: int = 0
    caption: str | None = Field(default=None, description="Подпись к изображению")

    model_config = ConfigDict(from_attributes=True)


class CommunityOpinionSchema(BaseModel):
    summary: str = Field(description="Синтезированная выжимка «Мнение общества»")
    comment_count: int = Field(description="Количество учтённых содержательных комментариев")
    generated_at: datetime = Field(description="Время генерации выжимки")

    model_config = ConfigDict(from_attributes=True)


class SourceCommentSchema(BaseModel):
    id: int
    external_id: str
    parent_external_id: str | None = None
    reply_depth: int = 0
    author_label: str | None = None
    body_text: str
    score: int | None = None
    selection_bucket: str = "latest"
    published_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


EnrichmentMediaStatus = Literal["idle", "pending", "completed", "failed"]
EnrichmentOpinionStatus = Literal["idle", "pending", "completed", "not_applicable", "failed"]


class FeedItemEnrichmentStatus(BaseModel):
    media: EnrichmentMediaStatus = Field(
        default="idle", description="Статус фоновой загрузки изображений"
    )
    opinion: EnrichmentOpinionStatus = Field(
        default="idle", description="Статус фонового сбора комментариев и «Мнения общества»"
    )


class FeedItemListItem(BaseModel):
    id: int
    title: str = Field(description="Название поста с исходным регистром")
    summary: str = Field(description="Краткое изложение поста (саммари от ИИ или выдержка)")
    author: str | None = Field(default=None, description="Автор публикации")
    published_at: datetime | None = Field(default=None, description="Дата и время поста")
    source: SourceBrief = Field(
        description="Источник публикации (для кластера — основной источник)"
    )
    original_url: str = Field(description="Ссылка на оригинальный пост")
    is_cluster: bool = Field(
        default=False,
        description="Признак: объединяет ли карточка несколько публикаций одного инфоповода",
    )
    cluster_id: int | None = Field(
        default=None, description="Идентификатор кластера, если карточка является кластером"
    )
    items_count: int = Field(
        default=1, description="Количество публикаций в событии (1 для одиночного, >1 для кластера)"
    )
    related_sources: list[SourceBrief] = Field(
        default_factory=list, description="Источники всех публикаций, входящих в данный инфоповод"
    )
    preview_image: FeedItemImageSchema | None = Field(
        default=None, description="Основное превью-изображение для свёрнутой карточки ленты"
    )

    model_config = ConfigDict(from_attributes=True)


class FeedItemDetail(BaseModel):
    id: int
    title: str = Field(description="Полное название поста")
    summary: str | None = Field(default=None, description="Краткое изложение поста")
    deep_summary: str | None = Field(
        default=None, description="Глубокий разбор публикации или инфоповода"
    )
    body_text: str = Field(description="Полный текст публикации")
    author: str | None = Field(default=None, description="Автор")
    published_at: datetime | None = Field(default=None, description="Дата и время поста")
    original_url: str = Field(description="Оригинальный URL")
    source: SourceBrief = Field(description="Источник публикации")
    tags: list[str] = Field(default_factory=list, description="Тематические теги/хабы")
    extracted_entities: dict[str, Any] | None = Field(
        default=None, description="Извлеченные сущности"
    )
    is_cluster: bool = Field(default=False, description="Признак кластера")
    cluster_id: int | None = Field(default=None, description="ID кластера")
    items_count: int = Field(default=1, description="Количество публикаций события")
    related_items: list[FeedItemListItem] = Field(
        default_factory=list, description="Список всех публикаций, входящих в кластер события"
    )
    images: list[FeedItemImageSchema] = Field(
        default_factory=list, description="Все изображения публикации или кластера"
    )
    community_opinion: CommunityOpinionSchema | None = Field(
        default=None, description="Выжимка «Мнение общества» по комментариям"
    )
    comments: list[SourceCommentSchema] = Field(
        default_factory=list, description="Сохранённые публичные комментарии"
    )
    enrichment: FeedItemEnrichmentStatus = Field(
        default_factory=FeedItemEnrichmentStatus,
        description="Состояние фонового обогащения медиа и «Мнения общества»",
    )

    model_config = ConfigDict(from_attributes=True)


class PaginatedFeedResponse(BaseModel):
    items: list[FeedItemListItem]
    total: int
    limit: int
    offset: int
