"""Единый предикат доступности единиц контента для пользовательской выдачи.

Правило используют лента, обратная связь, избранное и дайджест, чтобы «что видно»
и «что можно обработать» не расходились. Это проверка *возможности показа* по
включённому источнику, статусу обработки и наличию непустой AI-выжимки (`summary`),
а не факт показа конкретной карточки: учёта показов пока нет.

Важно про кластеры: участники `ContentCluster` не хранят `summary` в
`feed_items.summary` — AI-выжимка инфоповода хранится в `content_clusters.summary`.
"""

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.sql.elements import ColumnElement

from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus, SourceType
from app.models.feed_item import FeedItem
from app.models.source import Source
from app.models.user_source import UserSource

# Статусы, допустимые для карточки текущей ленты (standalone `NORMALIZED` виден,
# если у него уже сохранён `summary`, даже при временном сбое `importance`).
VISIBLE_PROCESSING_STATUSES = (ProcessingStatus.NORMALIZED, ProcessingStatus.PROCESSED)


def has_non_empty_text(column: ColumnElement[str | None]) -> ColumnElement[bool]:
    """Проверяет, что строковая колонка не NULL и содержит непробельный текст."""
    normalized = func.trim(
        func.replace(
            func.replace(func.replace(column, "\n", ""), "\r", ""),
            "\t",
            "",
        )
    )
    return and_(column.is_not(None), normalized != "")


def content_unit_has_summary() -> ColumnElement[bool]:
    """Проверяет наличие AI-выжимки для строки с `OUTER JOIN` на `ClusterItem`/`ContentCluster`.

    Для одиночной публикации требуется непустой `FeedItem.summary`, для участника
    кластера — непустой `ContentCluster.summary` (без требования `FeedItem.summary`).
    """
    return or_(
        and_(ClusterItem.cluster_id.is_(None), has_non_empty_text(FeedItem.summary)),
        and_(ClusterItem.cluster_id.is_not(None), has_non_empty_text(ContentCluster.summary)),
    )


def feed_item_visible(user_id: int) -> ColumnElement[bool]:
    """Базовая доступность публикации пользователю (без проверки `FeedItem.summary`).

    Используется также для участников видимого кластера: выжимка у кластера общая
    (`ContentCluster.summary`), а у его участников `FeedItem.summary` может быть NULL.
    """
    not_textless_telegram = or_(
        ~exists(
            select(Source.id)
            .where(
                Source.id == FeedItem.source_id,
                Source.type == SourceType.TELEGRAM,
            )
            .correlate(FeedItem)
        ),
        has_non_empty_text(FeedItem.body_text),
    )
    return and_(
        FeedItem.processing_status.in_(VISIBLE_PROCESSING_STATUSES),
        not_textless_telegram,
        exists(
            select(UserSource.id)
            .where(
                UserSource.user_id == user_id,
                UserSource.source_id == FeedItem.source_id,
                UserSource.enabled.is_(True),
            )
            .correlate(FeedItem)
        ),
    )


def standalone_feed_item_visible(user_id: int) -> ColumnElement[bool]:
    """Одиночная публикация: доступна пользователю, имеет `summary` и не в кластере."""
    return and_(
        feed_item_visible(user_id),
        has_non_empty_text(FeedItem.summary),
        ~exists(
            select(ClusterItem.id)
            .where(ClusterItem.feed_item_id == FeedItem.id)
            .correlate(FeedItem)
        ),
    )


def cluster_visible(user_id: int) -> ColumnElement[bool]:
    """Инфоповод виден при непустом `summary` кластера и доступном участнике.

    Подписка на все источники кластера не требуется: сводка может включать и
    другие источники. Наличие `FeedItem.summary` у участников не требуется.
    """
    member = (
        select(ClusterItem.id)
        .join(FeedItem, FeedItem.id == ClusterItem.feed_item_id)
        .where(ClusterItem.cluster_id == ContentCluster.id, feed_item_visible(user_id))
        .correlate(ContentCluster)
    )
    return and_(has_non_empty_text(ContentCluster.summary), exists(member))
