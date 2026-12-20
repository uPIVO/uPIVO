from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import DigestType
from app.schemas.feed import FeedItemListItem


def _validate_positive_source_ids(value: list[int] | None) -> list[int] | None:
    if value is None:
        return None
    if any(not isinstance(item, int) or isinstance(item, bool) or item < 1 for item in value):
        raise ValueError("source_ids должны содержать только положительные целые числа")
    return list(dict.fromkeys(value))


class DigestCreateRequest(BaseModel):
    user_id: int = Field(ge=1, description="ID пользователя")
    type: DigestType = Field(
        default=DigestType.GENERAL, description="Тип дайджеста: general или topic"
    )
    topic: str | None = Field(default=None, description="Тема (обязательна для topic дайджеста)")
    period_hours: int | None = Field(
        default=None, ge=1, le=168,
        description="Период выборки новостей в часах (по умолчанию из настроек пользователя или 24)"
    )
    max_items: int | None = Field(
        default=None, ge=1, le=100,
        description="Лимит инфоповодов (по умолчанию из настроек пользователя или 15)"
    )
    source_ids: list[int] | None = Field(
        default=None,
        description="Список ID источников пользователя (null или [] — все активные источники)",
    )

    @field_validator("source_ids")
    @classmethod
    def _validate_source_ids(cls, value: list[int] | None) -> list[int] | None:
        return _validate_positive_source_ids(value)


class DigestSettingsResponse(BaseModel):
    """Пользовательские настройки генерации дайджестов."""

    user_id: int
    period_hours: int = Field(ge=1, le=168, description="Период сбора новостей в часах")
    max_items: int = Field(ge=1, le=100, description="Максимальное число инфоповодов")
    default_type: DigestType = Field(
        default=DigestType.GENERAL, description="Тип дайджеста по умолчанию: general или topic"
    )
    schedule_time: str = Field(
        default="20:00",
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Время расписания в формате HH:MM",
    )
    source_ids: list[int] | None = Field(
        default=None,
        description="Выбранные ID источников (null — все активные)",
    )
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class DigestSettingsUpdateRequest(BaseModel):
    """Запрос на обновление настроек генерации дайджестов."""

    period_hours: int | None = Field(
        default=None, ge=1, le=168, description="Период сбора новостей в часах (1-168)"
    )
    max_items: int | None = Field(
        default=None, ge=1, le=100, description="Максимальное количество инфоповодов (1-100)"
    )
    default_type: DigestType | None = Field(
        default=None, description="Тип дайджеста по умолчанию: general или topic"
    )
    schedule_time: str | None = Field(
        default=None,
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Время расписания в формате HH:MM (00:00–23:59)",
    )
    source_ids: list[int] | None = Field(
        default=None,
        description="Список ID источников пользователя (null или [] — все активные)",
    )

    @field_validator("source_ids")
    @classmethod
    def _validate_source_ids(cls, value: list[int] | None) -> list[int] | None:
        return _validate_positive_source_ids(value)


class DigestSourceLink(BaseModel):
    """Ссылка на первоисточник в блоке дайджеста."""

    name: str
    url: str


class DigestStoryBlock(BaseModel):
    """Структурированный пункт дайджеста (главная история или одна из остальных тем)."""

    order: int = 0
    title: str
    body: str
    sources: list[DigestSourceLink] = Field(default_factory=list)
    item_id: int | None = None


class DigestListItem(BaseModel):
    """Карточка/плашка дайджеста для вкладки дайджестов."""

    id: int
    user_id: int
    type: DigestType
    title: str = Field(
        description="Заголовок дайджеста, напр. 'Общий дайджест за 18.10.2026 19:30'"
    )
    display_title: str = Field(
        default="",
        description="Человекопонятный заголовок выпуска (Утренний дайджест и т.п.)",
    )
    topic: str | None = None
    preview: str = Field(description="Краткое превью дайджеста без обрыва на полуслове")
    teaser: str = Field(
        default="",
        description="Тизер выпуска в формате 'Главное: тема 1, тема 2'",
    )
    reading_time_minutes: int = Field(
        default=1, description="Оценочное время чтения выпуска в минутах"
    )
    period_start: datetime
    period_end: datetime
    items_count: int = Field(description="Количество публикаций в дайджесте")
    is_favorite: bool = Field(description="Сохранён ли в избранное")
    folder_id: int | None = Field(default=None, description="ID папки, в которую сохранён дайджест")
    created_at: datetime = Field(description="Время создания дайджеста")

    model_config = ConfigDict(from_attributes=True)


class DigestDetailResponse(BaseModel):
    """Полный развернутый дайджест при клике на плашку."""

    id: int
    user_id: int
    type: DigestType
    title: str
    display_title: str = ""
    topic: str | None = None
    summary_text: str = Field(description="Полный текст сводки дайджеста")
    reading_time_minutes: int = 1
    main_story: DigestStoryBlock | None = None
    other_stories: list[DigestStoryBlock] = Field(default_factory=list)
    period_start: datetime
    period_end: datetime
    items_count: int
    is_favorite: bool
    folder_id: int | None = None
    created_at: datetime
    items: list[FeedItemListItem] = Field(
        default_factory=list, description="Список публикаций, вошедших в дайджест"
    )

    model_config = ConfigDict(from_attributes=True)


class DigestFavoriteUpdateRequest(BaseModel):
    """Опциональное тело для сохранения дайджеста в избранное и/или папку."""

    is_favorite: bool | None = None
    folder_id: int | None = Field(default=None, ge=1)


class DigestToggleFavoriteResponse(BaseModel):
    id: int
    is_favorite: bool
    folder_id: int | None = None
    message: str
