"""Service for generating, retrieving, cleaning up, and favoriting user digests."""

import logging
import re
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import String, cast, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app.core.config import get_settings
from app.db.introspect import has_column, has_table
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.digest import Digest, DigestItem
from app.models.digest_setting import UserDigestSetting
from app.models.enums import DigestType
from app.models.feed_item import FeedItem
from app.models.folder import Folder
from app.models.source import Source
from app.models.user_item_score import UserItemScore
from app.models.user_source import UserSource
from app.schemas.digest import (
    DigestCreateRequest,
    DigestDetailResponse,
    DigestFavoriteUpdateRequest,
    DigestListItem,
    DigestSettingsResponse,
    DigestSettingsUpdateRequest,
    DigestSourceLink,
    DigestStoryBlock,
)
from app.schemas.feed import FeedItemListItem, SourceBrief
from app.services.ranking import calculate_card_rank
from app.services.users import require_user
from app.services.visibility import content_unit_has_summary, feed_item_visible
from app.utils.text import (
    clean_plain_text,
    estimate_reading_time_minutes,
    truncate_complete_sentences,
)

logger = logging.getLogger(__name__)

_FOOTNOTE_LINE_RE = re.compile(r"^\*Источники?:\s*(.+)\*$", re.MULTILINE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_OTHER_STORY_SPLIT_RE = re.compile(r"(?m)^\*\*(\d+)\.\s+")


def _resolve_display_timezone(tz_name: str | None = None) -> tzinfo:
    name = (tz_name or get_settings().digest_display_timezone).strip() or "Europe/Moscow"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        logger.warning("Неизвестная таймзона дайджеста %r, используем UTC+3.", name)
        return timezone(timedelta(hours=3))


def _format_display_title(
    digest_type: DigestType | str,
    topic: str | None,
    created_at: datetime | None,
    tz: tzinfo | None = None,
) -> str:
    """Формирует человекопонятный заголовок выпуска дайджеста без штампа даты/времени."""
    if str(digest_type) == DigestType.TOPIC.value and topic and topic.strip():
        return f"Дайджест: {topic.strip()}"
    if created_at is None:
        hour = 12
    else:
        target_tz = tz if tz is not None else _resolve_display_timezone()
        utc_dt = (
            created_at.replace(tzinfo=UTC)
            if created_at.tzinfo is None
            else created_at.astimezone(UTC)
        )
        hour = utc_dt.astimezone(target_tz).hour
    if 5 <= hour <= 11:
        return "Утренний дайджест"
    if 12 <= hour <= 17:
        return "Дневной дайджест"
    return "Вечерний дайджест"


def _build_digest_teaser(items_snapshot: list | None, summary_text: str) -> str:
    """Формирует цельный тизер вида 'Главное: тема 1, тема 2' без обрыва на полуслове."""
    titles: list[str] = []
    if isinstance(items_snapshot, list):
        for item in items_snapshot:
            if isinstance(item, dict):
                raw_title = item.get("title")
                if isinstance(raw_title, str):
                    cleaned = clean_plain_text(raw_title)
                    if cleaned:
                        titles.append(cleaned)

    if titles:
        prefix = "Главное: "
        max_total = 220
        available = max_total - len(prefix)
        selected: list[str] = []
        current_len = 0
        for title in titles[:4]:
            sep_len = 2 if selected else 0
            if current_len + sep_len + len(title) <= available:
                selected.append(title)
                current_len += sep_len + len(title)
            elif not selected:
                selected.append(truncate_complete_sentences(title, available))
                break
            else:
                break
        return prefix + ", ".join(selected)

    cleaned_fallback = re.sub(r"^\s*#{1,6}\s+", "", summary_text, flags=re.MULTILINE)
    return truncate_complete_sentences(clean_plain_text(cleaned_fallback), 200)


def _extract_story_footnotes(summary_text: str | None) -> dict[int, list[DigestSourceLink]]:
    """Извлекает ссылки источников из сносок `*Источник(и): ...*` документа Карточки 4."""
    if not summary_text or "#### Главное в подборке" not in summary_text:
        return {}

    footnotes: dict[int, list[DigestSourceLink]] = {}

    def _parse_block_links(block: str) -> list[DigestSourceLink]:
        match = _FOOTNOTE_LINE_RE.search(block)
        if not match:
            return []
        return [
            DigestSourceLink(name=name, url=url)
            for name, url in _MD_LINK_RE.findall(match.group(1))
            if url
        ]

    _, after_main = summary_text.split("#### Главное в подборке", 1)
    if "#### Остальные темы" in after_main:
        main_part, others_part = after_main.split("#### Остальные темы", 1)
    else:
        main_part, others_part = after_main, ""

    main_links = _parse_block_links(main_part)
    if main_links:
        footnotes[0] = main_links

    if others_part:
        parts = _OTHER_STORY_SPLIT_RE.split(others_part)
        for i in range(1, len(parts), 2):
            if i + 1 < len(parts):
                order_idx = int(parts[i])
                block_links = _parse_block_links(parts[i + 1])
                if block_links:
                    footnotes[order_idx] = block_links

    return footnotes


def _build_story_blocks(
    items: list[FeedItemListItem],
    summary_text: str | None,
) -> tuple[DigestStoryBlock | None, list[DigestStoryBlock]]:
    """Собирает `main_story` и `other_stories` из снимка карточек и текста сводки."""
    if not items:
        return None, []

    footnotes = _extract_story_footnotes(summary_text)

    def _sources_for(order_idx: int, item: FeedItemListItem) -> list[DigestSourceLink]:
        parsed = footnotes.get(order_idx)
        if parsed:
            return parsed
        if item.original_url:
            return [DigestSourceLink(name=item.source.name, url=item.original_url)]
        return []

    first = items[0]
    main_story = DigestStoryBlock(
        order=0,
        title=first.title,
        body=truncate_complete_sentences(first.summary or "", 450),
        sources=_sources_for(0, first),
        item_id=first.id,
    )
    other_stories = [
        DigestStoryBlock(
            order=idx,
            title=item.title,
            body=truncate_complete_sentences(item.summary or "", 450),
            sources=_sources_for(idx, item),
            item_id=item.id,
        )
        for idx, item in enumerate(items[1:], 1)
    ]
    return main_story, other_stories


class DigestFolderNotFoundError(LookupError):
    """Папка не найдена или не принадлежит пользователю."""


class DigestService:
    def __init__(self, db: Session):
        self.db = db

    def _has_digest_folder_column(self) -> bool:
        return has_column(self.db, "digests", "folder_id")

    def _has_extended_settings_columns(self) -> bool:
        return (
            has_column(self.db, "user_digest_settings", "default_type")
            and has_column(self.db, "user_digest_settings", "schedule_time")
            and has_column(self.db, "user_digest_settings", "source_ids")
        )

    def _load_settings_row(self, user_id: int) -> UserDigestSetting | None:
        stmt = select(UserDigestSetting).where(UserDigestSetting.user_id == user_id)
        if self._has_extended_settings_columns():
            stmt = stmt.options(
                undefer(UserDigestSetting.default_type),
                undefer(UserDigestSetting.schedule_time),
                undefer(UserDigestSetting.source_ids),
            )
        return self.db.scalar(stmt)

    def _load_digest_row(self, digest_id: int) -> Digest | None:
        stmt = select(Digest).where(Digest.id == digest_id)
        if self._has_digest_folder_column():
            stmt = stmt.options(undefer(Digest.folder_id))
        return self.db.scalar(stmt)

    def _resolve_folder_id(self, user_id: int, folder_id: int | None) -> int | None:
        if folder_id is None:
            return None
        if not self._has_digest_folder_column() or not has_table(self.db, "folders"):
            raise DigestFolderNotFoundError(f"Folder {folder_id} not found for user {user_id}")
        folder = self.db.scalar(
            select(Folder).where(Folder.id == folder_id, Folder.user_id == user_id)
        )
        if folder is None:
            raise DigestFolderNotFoundError(f"Folder {folder_id} not found for user {user_id}")
        return folder.id

    def generate_digest(self, request: DigestCreateRequest) -> DigestDetailResponse:
        """
        Генерация дайджеста по запросу пользователя:
        1. Очистка старых дайджестов (> 3 дней), которые не в избранном.
        2. Определение временного окна: [now - period_hours, now].
        3. Поиск статей из активных источников пользователя.
        4. Исключение дублей: если новость уже попадала в предыдущий дайджест этого пользователя,
           она включается СНОВА ТОЛЬКО если у неё updated_at > даты включения в прошлый дайджест.
        5. Группировка публикаций одного кластера в единую историю (одна карточка на инфоповод).
        6. Сортировка по важности (importance_score DESC, published_at DESC).
        7. Формирование саммари-сводки.
        8. Сохранение дайджеста и связей в БД.
        """
        require_user(self.db, request.user_id)
        # Автоматическая очистка просроченных (> 3 дней не избранных)
        self.cleanup_expired_digests(days=3)

        settings = self.get_or_create_settings(request.user_id)
        effective_period_hours = (
            request.period_hours if request.period_hours is not None else settings.period_hours
        )
        effective_max_items = (
            request.max_items if request.max_items is not None else settings.max_items
        )
        has_ext_settings = self._has_extended_settings_columns()
        if "source_ids" in request.model_fields_set:
            effective_source_ids = request.source_ids
        elif has_ext_settings:
            effective_source_ids = settings.source_ids
        else:
            effective_source_ids = None

        now = datetime.now(UTC).replace(tzinfo=None)
        period_start = now - timedelta(hours=effective_period_hours)
        period_end = now

        # Базовый запрос публикаций пользователя за период с информацией о кластерах
        has_display_name = has_column(self.db, "user_sources", "display_name")
        base_cols = [
            FeedItem,
            Source,
            ClusterItem.cluster_id,
            ClusterItem.is_primary,
            ContentCluster.title.label("cluster_title"),
            ContentCluster.summary.label("cluster_summary"),
            ContentCluster.importance_score.label("cluster_importance_score"),
        ]
        if has_display_name:
            base_cols.append(
                func.coalesce(UserSource.display_name, Source.name).label("source_display_name")
            )
        base_query = (
            select(*base_cols)
            .join(Source, FeedItem.source_id == Source.id)
            .join(
                UserSource,
                (UserSource.source_id == Source.id)
                & (UserSource.user_id == request.user_id)
                & (UserSource.enabled.is_(True)),
            )
            .outerjoin(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
            .outerjoin(ContentCluster, ContentCluster.id == ClusterItem.cluster_id)
            .where(
                feed_item_visible(request.user_id),
                content_unit_has_summary(),
                or_(
                    (FeedItem.published_at >= period_start) & (FeedItem.published_at <= period_end),
                    (FeedItem.collected_at >= period_start) & (FeedItem.collected_at <= period_end),
                ),
            )
        )

        # Фильтрация по выбранным источникам пользователя (пустой список/None — все активные)
        if effective_source_ids:
            base_query = base_query.where(Source.id.in_(effective_source_ids))

        # Тематическая фильтрация
        if request.type == DigestType.TOPIC and request.topic and request.topic.strip():
            clean_topic = request.topic.strip()
            pattern = f"%{clean_topic}%"
            raw_payload_text = cast(FeedItem.raw_payload, String)
            topic_filter = or_(
                FeedItem.title.ilike(pattern),
                FeedItem.summary.ilike(pattern),
                FeedItem.body_text.ilike(pattern),
                raw_payload_text.ilike(pattern),
                ContentCluster.title.ilike(pattern),
                ContentCluster.summary.ilike(pattern),
            )
            base_query = base_query.where(topic_filter)

        # Сортировка: важность (importance_score), затем дата публикации
        base_query = base_query.order_by(
            func.coalesce(ContentCluster.importance_score, FeedItem.importance_score)
            .desc()
            .nulls_last(),
            FeedItem.published_at.desc().nulls_last(),
            FeedItem.id.desc(),
        )

        candidates = self.db.execute(base_query).all()

        # Проверка дедупликации: исключаем то, что уже было в прошлых дайджестах этого пользователя,
        # ЕСЛИ только пост не обновился (updated_at > included_updated_at)
        candidate_ids = [row[0].id for row in candidates]
        previously_included: dict[int, datetime | None] = {}
        if candidate_ids:
            past_items_query = (
                select(DigestItem.feed_item_id, func.max(DigestItem.included_updated_at))
                .join(Digest, DigestItem.digest_id == Digest.id)
                .where(
                    Digest.user_id == request.user_id,
                    DigestItem.feed_item_id.in_(candidate_ids),
                )
                .group_by(DigestItem.feed_item_id)
            )
            for feed_id, last_update in self.db.execute(past_items_query).all():
                previously_included[feed_id] = last_update

        # Группировка в карточки историй с дедупликацией
        story_cards: list[dict] = []
        cluster_map: dict[int, int] = {}
        source_display_names: dict[int, str] = {}

        for row in candidates:
            if has_display_name:
                (
                    feed_item,
                    source,
                    cluster_id,
                    is_primary,
                    cluster_title,
                    cluster_summary,
                    cluster_importance,
                    source_display_name,
                ) = row
                source_display_names[source.id] = source_display_name or source.name
            else:
                (
                    feed_item,
                    source,
                    cluster_id,
                    is_primary,
                    cluster_title,
                    cluster_summary,
                    cluster_importance,
                ) = row
                source_display_names[source.id] = source.name

            if cluster_id is not None:
                if cluster_id in cluster_map:
                    card = story_cards[cluster_map[cluster_id]]
                    card["feed_items"].append((feed_item, source, bool(is_primary)))
                    if is_primary:
                        card["primary_item"] = feed_item
                        card["primary_source"] = source
                else:
                    cluster_map[cluster_id] = len(story_cards)
                    story_cards.append(
                        {
                            "is_cluster": True,
                            "cluster_id": cluster_id,
                            "cluster_title": cluster_title,
                            "cluster_summary": cluster_summary,
                            "importance_score": cluster_importance or feed_item.importance_score,
                            "primary_item": feed_item,
                            "primary_source": source,
                            "feed_items": [(feed_item, source, bool(is_primary))],
                        }
                    )
            else:
                story_cards.append(
                    {
                        "is_cluster": False,
                        "cluster_id": None,
                        "cluster_title": None,
                        "cluster_summary": None,
                        "importance_score": feed_item.importance_score,
                        "primary_item": feed_item,
                        "primary_source": source,
                        "feed_items": [(feed_item, source, False)],
                    }
                )

        # A new member makes the matching cluster card eligible again. Keep already
        # seen members that also passed the period, topic and subscription filters.
        def is_new_or_updated(item: FeedItem) -> bool:
            if item.id not in previously_included:
                return True
            last_seen_update = previously_included[item.id]
            return bool(
                item.updated_at and (last_seen_update is None or item.updated_at > last_seen_update)
            )

        story_cards = [
            card
            for card in story_cards
            if any(is_new_or_updated(item) for item, _, _ in card["feed_items"])
        ]

        # Load user_item_scores for candidates
        candidate_feed_ids = [row[0].id for row in candidates]
        candidate_cluster_ids = [row[2] for row in candidates if row[2] is not None]

        user_scores_by_feed: dict[int, float] = {}
        user_scores_by_cluster: dict[int, float] = {}

        if candidate_feed_ids or candidate_cluster_ids:
            score_filters = []
            if candidate_feed_ids:
                score_filters.append(UserItemScore.feed_item_id.in_(candidate_feed_ids))
            if candidate_cluster_ids:
                score_filters.append(UserItemScore.cluster_id.in_(candidate_cluster_ids))

            scores_query = select(UserItemScore).where(
                UserItemScore.user_id == request.user_id,
                or_(*score_filters),
            )
            for sc in self.db.execute(scores_query).scalars().all():
                if sc.feed_item_id and sc.relevance_score is not None:
                    user_scores_by_feed[sc.feed_item_id] = sc.relevance_score
                if sc.cluster_id and sc.relevance_score is not None:
                    user_scores_by_cluster[sc.cluster_id] = sc.relevance_score

        # Rank all eligible story cards
        for card in story_cards:
            if card["is_cluster"]:
                for f_item, _src, is_prim in card["feed_items"]:
                    if is_prim:
                        card["primary_item"] = f_item
                        card["primary_source"] = _src
                        break

            rank = calculate_card_rank(
                is_cluster=card["is_cluster"],
                cluster_id=card["cluster_id"],
                primary_item=card["primary_item"],
                feed_items=card["feed_items"],
                cluster_importance=card.get("importance_score"),
                user_scores_by_feed=user_scores_by_feed,
                user_scores_by_cluster=user_scores_by_cluster,
                now=now,
            )
            card["rank_score"] = rank

        # Sort by rank_score DESC, importance_score DESC, published_at DESC, id DESC
        def _digest_card_sort_key(c: dict) -> tuple:
            p_item = c["primary_item"]
            pub = p_item.published_at or p_item.collected_at or datetime.min
            imp = c.get("importance_score") or getattr(p_item, "importance_score", None) or 0.0
            return (c["rank_score"], imp, pub, p_item.id)

        story_cards.sort(key=_digest_card_sort_key, reverse=True)

        # Ограничиваем топ материалов для одного дайджеста согласно настройкам (по умолчанию 15)
        story_cards = story_cards[:effective_max_items]

        # Преобразуем отобранные истории в FeedItemListItem
        selected_card_items: list[FeedItemListItem] = []
        all_included_feed_items: list[FeedItem] = []

        for card in story_cards:
            primary_item: FeedItem = card["primary_item"]
            primary_source: Source = card["primary_source"]
            if card["is_cluster"]:
                for f_item, src, is_prim in card["feed_items"]:
                    if is_prim:
                        primary_item = f_item
                        primary_source = src
                        break

            # Title
            if card["is_cluster"] and card["cluster_title"]:
                title_text = card["cluster_title"].strip()
            else:
                title_text = (primary_item.title or "Без названия").strip()

            # Summary
            if card["is_cluster"] and card["cluster_summary"]:
                summary_text = card["cluster_summary"].strip()
            else:
                summary_text = primary_item.summary
                if not summary_text:
                    summary_text = truncate_complete_sentences(
                        primary_item.body_text or "", 450
                    )

            # Related sources
            seen_source_ids = set()
            related_sources: list[SourceBrief] = []
            for f_item, src, _ in card["feed_items"]:
                all_included_feed_items.append(f_item)
                if src.id not in seen_source_ids:
                    seen_source_ids.add(src.id)
                    related_sources.append(
                        SourceBrief(
                            id=src.id,
                            name=source_display_names.get(src.id, src.name),
                            type=src.type,
                        )
                    )

            selected_card_items.append(
                FeedItemListItem(
                    id=primary_item.id,
                    title=title_text,
                    summary=summary_text,
                    published_at=primary_item.published_at,
                    source=SourceBrief(
                        id=primary_source.id,
                        name=source_display_names.get(primary_source.id, primary_source.name),
                        type=primary_source.type,
                    ),
                    original_url=primary_item.original_url,
                    is_cluster=card["is_cluster"],
                    cluster_id=card["cluster_id"],
                    items_count=len(card["feed_items"]),
                    related_sources=related_sources,
                )
            )

        # Формируем заголовок дайджеста
        time_str = now.strftime("%d.%m.%Y %H:%M")
        if request.type == DigestType.TOPIC and request.topic:
            title = f"Дайджест: {request.topic.strip()} ({time_str})"
        else:
            title = f"Общий дайджест за {time_str}"
        display_title = _format_display_title(request.type, request.topic, now)

        # Генерация сводки
        summary_text = self._build_digest_summary_from_cards(
            title=display_title,
            cards=story_cards,
            topic=request.topic,
            source_names=source_display_names,
        )

        # Сохранение в БД
        digest = Digest(
            user_id=request.user_id,
            type=request.type,
            title=title,
            topic=request.topic.strip() if request.topic else None,
            summary_text=summary_text,
            period_start=period_start,
            period_end=period_end,
            items_count=len(selected_card_items),
            items_snapshot=[item.model_dump(mode="json") for item in selected_card_items],
            is_favorite=False,
            created_at=now,
        )
        self.db.add(digest)
        self.db.flush()

        # Добавляем ссылки на вошедшие элементы
        for feed_item in all_included_feed_items:
            self.db.add(
                DigestItem(
                    digest_id=digest.id,
                    feed_item_id=feed_item.id,
                    included_updated_at=feed_item.updated_at,
                )
            )

        self.db.commit()

        main_story, other_stories = _build_story_blocks(selected_card_items, digest.summary_text)
        reading_time_minutes = estimate_reading_time_minutes(digest.summary_text)

        # Формируем ответ
        has_folder_col = self._has_digest_folder_column()
        return DigestDetailResponse(
            id=digest.id,
            user_id=digest.user_id,
            type=digest.type,
            title=digest.title,
            display_title=display_title,
            topic=digest.topic,
            summary_text=digest.summary_text,
            reading_time_minutes=reading_time_minutes,
            main_story=main_story,
            other_stories=other_stories,
            period_start=digest.period_start,
            period_end=digest.period_end,
            items_count=digest.items_count,
            is_favorite=digest.is_favorite,
            folder_id=digest.folder_id if has_folder_col else None,
            created_at=digest.created_at,
            items=selected_card_items,
        )

    def list_user_digests(
        self,
        user_id: int,
        digest_type: DigestType | None = None,
        only_favorites: bool = False,
    ) -> list[DigestListItem]:
        """Получить список карточек/плашек дайджестов пользователя."""
        require_user(self.db, user_id)
        has_folder_col = self._has_digest_folder_column()
        query = select(Digest).where(Digest.user_id == user_id)
        if has_folder_col:
            query = query.options(undefer(Digest.folder_id))

        if digest_type:
            query = query.where(Digest.type == digest_type)
        if only_favorites:
            query = query.where(Digest.is_favorite.is_(True))

        query = query.order_by(Digest.created_at.desc(), Digest.id.desc())
        digests = self.db.scalars(query).all()

        results: list[DigestListItem] = []
        for d in digests:
            display_title = _format_display_title(d.type, d.topic, d.created_at)
            teaser = _build_digest_teaser(d.items_snapshot, d.summary_text)
            reading_time_minutes = estimate_reading_time_minutes(d.summary_text)

            results.append(
                DigestListItem(
                    id=d.id,
                    user_id=d.user_id,
                    type=d.type,
                    title=d.title,
                    display_title=display_title,
                    topic=d.topic,
                    preview=teaser,
                    teaser=teaser,
                    reading_time_minutes=reading_time_minutes,
                    period_start=d.period_start,
                    period_end=d.period_end,
                    items_count=d.items_count,
                    is_favorite=d.is_favorite,
                    folder_id=d.folder_id if has_folder_col else None,
                    created_at=d.created_at,
                )
            )
        return results

    def get_digest_detail(self, user_id: int, digest_id: int) -> DigestDetailResponse | None:
        """Получить только собственный дайджест пользователя."""
        require_user(self.db, user_id)
        has_folder_col = self._has_digest_folder_column()
        digest = self._load_digest_row(digest_id)
        if digest is None or digest.user_id != user_id:
            return None

        items = [FeedItemListItem.model_validate(item) for item in (digest.items_snapshot or [])]
        display_title = _format_display_title(digest.type, digest.topic, digest.created_at)
        reading_time_minutes = estimate_reading_time_minutes(digest.summary_text)
        main_story, other_stories = _build_story_blocks(items, digest.summary_text)

        return DigestDetailResponse(
            id=digest.id,
            user_id=digest.user_id,
            type=digest.type,
            title=digest.title,
            display_title=display_title,
            topic=digest.topic,
            summary_text=digest.summary_text,
            reading_time_minutes=reading_time_minutes,
            main_story=main_story,
            other_stories=other_stories,
            period_start=digest.period_start,
            period_end=digest.period_end,
            items_count=digest.items_count,
            is_favorite=digest.is_favorite,
            folder_id=digest.folder_id if has_folder_col else None,
            created_at=digest.created_at,
            items=items,
        )

    def delete_digest(self, user_id: int, digest_id: int) -> bool:
        """Удалить собственный дайджест пользователя."""
        require_user(self.db, user_id)
        digest = self.db.get(Digest, digest_id)
        if digest is None or digest.user_id != user_id:
            return False
        if has_table(self.db, "digest_items"):
            self.db.execute(delete(DigestItem).where(DigestItem.digest_id == digest_id))
        self.db.delete(digest)
        self.db.commit()
        return True

    def toggle_favorite(
        self,
        user_id: int,
        digest_id: int,
        payload: DigestFavoriteUpdateRequest | None = None,
    ) -> tuple[bool, int | None] | None:
        """Обновить избранное и/или папку дайджеста. Пустое тело переключает флаг."""
        require_user(self.db, user_id)
        has_folder_col = self._has_digest_folder_column()
        digest = self._load_digest_row(digest_id)
        if digest is None or digest.user_id != user_id:
            return None

        fields_set = payload.model_fields_set if payload is not None else set()
        if not fields_set:
            digest.is_favorite = not digest.is_favorite
            if not digest.is_favorite and has_folder_col:
                digest.folder_id = None
        else:
            assert payload is not None
            if "folder_id" in fields_set:
                resolved_folder = self._resolve_folder_id(user_id, payload.folder_id)
                if has_folder_col:
                    digest.folder_id = resolved_folder
                if "is_favorite" not in fields_set and payload.folder_id is not None:
                    digest.is_favorite = True
            if "is_favorite" in fields_set and payload.is_favorite is not None:
                digest.is_favorite = payload.is_favorite
                if not payload.is_favorite and "folder_id" not in fields_set and has_folder_col:
                    digest.folder_id = None

        self.db.commit()
        folder_id = digest.folder_id if has_folder_col else None
        return digest.is_favorite, folder_id

    def cleanup_expired_digests(self, days: int = 3) -> int:
        """Удаляет дайджесты старше указанного количества дней (кроме сохранённых в избранное)."""
        cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
        statement = delete(Digest).where(
            Digest.created_at < cutoff,
            Digest.is_favorite.is_(False),
        )
        result = self.db.execute(statement)
        self.db.commit()
        return result.rowcount or 0

    def _build_digest_summary_from_cards(
        self,
        title: str,
        cards: list[dict],
        topic: str | None,
        source_names: dict[int, str] | None = None,
    ) -> str:
        """Сборка единого документа дайджеста формата Карточки 4 («мини-газета»)."""
        if not cards:
            topic_hint = f" по теме «{topic.strip()}»" if topic and topic.strip() else ""
            return (
                f"### {title}\n\nЗа прошедший период новых значимых публикаций{topic_hint} "
                "в ваших источниках не обнаружено."
            )

        names = source_names or {}

        def _extract_card_parts(card: dict) -> tuple[str, str, list[tuple[str, str]]]:
            primary_item: FeedItem = card["primary_item"]
            primary_source: Source = card["primary_source"]
            if card["is_cluster"]:
                for f_item, src, is_prim in card["feed_items"]:
                    if is_prim:
                        primary_item = f_item
                        primary_source = src
                        break

            if card["is_cluster"] and card["cluster_title"]:
                post_title = card["cluster_title"].strip()
            else:
                post_title = (primary_item.title or "Без названия").strip()

            if card["is_cluster"] and card["cluster_summary"]:
                raw_body = card["cluster_summary"].strip()
            else:
                raw_body = (primary_item.summary or "").strip() or (
                    primary_item.body_text or ""
                ).strip()
            body = truncate_complete_sentences(raw_body, 450)

            source_links: list[tuple[str, str]] = []
            seen_names: set[str] = set()
            if primary_item.original_url:
                primary_name = names.get(primary_source.id, primary_source.name)
                seen_names.add(primary_name)
                source_links.append((primary_name, primary_item.original_url))
            for f_item, src, _ in card["feed_items"]:
                src_name = names.get(src.id, src.name)
                if src_name not in seen_names and f_item.original_url:
                    seen_names.add(src_name)
                    source_links.append((src_name, f_item.original_url))

            return post_title, body, source_links

        def _format_footnote(source_links: list[tuple[str, str]]) -> str:
            links_md = ", ".join(f"[{name}]({url})" for name, url in source_links)
            if len(source_links) > 1:
                return f"*Источники: {links_md}*"
            if links_md:
                return f"*Источник: {links_md}*"
            return ""

        main_title, main_body, main_sources = _extract_card_parts(cards[0])
        main_footnote = _format_footnote(main_sources)

        sections: list[str] = ["#### Главное в подборке"]
        main_parts = [f"**{main_title}**"]
        if main_body:
            main_parts.append(main_body)
        if main_footnote:
            main_parts.append(main_footnote)
        sections.append("\n\n".join(main_parts))

        if len(cards) > 1:
            sections.append("---")
            sections.append("#### Остальные темы")
            for idx, card in enumerate(cards[1:], 1):
                post_title, body, source_links = _extract_card_parts(card)
                footnote = _format_footnote(source_links)
                item_parts = [f"**{idx}. {post_title}**"]
                if body:
                    item_parts.append(body)
                if footnote:
                    item_parts.append(footnote)
                sections.append("\n\n".join(item_parts))

        return "\n\n".join(sections)

    def get_or_create_settings(self, user_id: int) -> UserDigestSetting:
        """Получить настройки или безопасно создать их при первом обращении."""
        require_user(self.db, user_id)
        settings = self._load_settings_row(user_id)
        if not settings:
            settings = UserDigestSetting(user_id=user_id, period_hours=24, max_items=15)
            try:
                # Concurrent first GET/PUT/generate requests can race on user_id.
                # A savepoint rolls back only our insert, preserving the session.
                with self.db.begin_nested():
                    self.db.add(settings)
                    self.db.flush()
            except IntegrityError:
                settings = self._load_settings_row(user_id)
                if settings is None:
                    raise
            else:
                self.db.commit()
                reloaded = self._load_settings_row(user_id)
                if reloaded is not None:
                    settings = reloaded
        return settings

    def _settings_response(self, settings: UserDigestSetting) -> DigestSettingsResponse:
        has_ext = self._has_extended_settings_columns()
        raw_default_type = settings.default_type if has_ext else DigestType.GENERAL.value
        return DigestSettingsResponse(
            user_id=settings.user_id,
            period_hours=settings.period_hours,
            max_items=settings.max_items,
            default_type=DigestType(raw_default_type or DigestType.GENERAL.value),
            schedule_time=(settings.schedule_time if has_ext else None) or "20:00",
            source_ids=settings.source_ids if has_ext else None,
            updated_at=settings.updated_at,
        )

    def get_settings(self, user_id: int) -> DigestSettingsResponse:
        """Получить настройки дайджестов пользователя в виде схемы ответа."""
        settings = self.get_or_create_settings(user_id)
        return self._settings_response(settings)

    def update_settings(
        self, user_id: int, request: DigestSettingsUpdateRequest
    ) -> DigestSettingsResponse:
        """Обновить настройки генерации дайджестов пользователя."""
        settings = self.get_or_create_settings(user_id)
        has_ext = self._has_extended_settings_columns()
        changed = False

        if request.period_hours is not None:
            settings.period_hours = request.period_hours
            changed = True
        if request.max_items is not None:
            settings.max_items = request.max_items
            changed = True
        if has_ext:
            if request.default_type is not None:
                settings.default_type = request.default_type.value
                changed = True
            if request.schedule_time is not None:
                settings.schedule_time = request.schedule_time
                changed = True
            if "source_ids" in request.model_fields_set:
                settings.source_ids = request.source_ids
                changed = True

        if changed:
            settings.updated_at = datetime.now(UTC).replace(tzinfo=None)
            self.db.add(settings)
            self.db.commit()
            reloaded = self._load_settings_row(user_id)
            if reloaded is not None:
                settings = reloaded

        return self._settings_response(settings)

