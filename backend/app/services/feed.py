"""Service for generating personalized user news feed and detailed item view."""

import logging
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import String, and_, case, cast, func, or_, select
from sqlalchemy.orm import Session, aliased, defer

from app.ai.analysis_metadata import extract_ai_title, extract_deep_summary
from app.core.redis import ContentUnitKind, get_enrichment_status
from app.db.introspect import has_column, has_table
from app.models.community_opinion import CommunityOpinionSummary
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import SourceType
from app.models.feed_item import FeedItem
from app.models.feed_item_image import FeedItemImage
from app.models.source import Source
from app.models.source_comment import SourceComment
from app.models.user_item_score import UserItemScore
from app.models.user_source import UserSource
from app.schemas.feed import (
    CommunityOpinionSchema,
    FeedItemDetail,
    FeedItemEnrichmentStatus,
    FeedItemImageSchema,
    FeedItemListItem,
    PaginatedFeedResponse,
    SourceBrief,
    SourceCommentSchema,
)
from app.services.media import build_media_public_url
from app.services.ranking import calculate_card_rank
from app.services.users import require_user
from app.services.visibility import content_unit_has_summary, feed_item_visible
from app.utils.text import truncate_complete_sentences

logger = logging.getLogger(__name__)


def _image_to_schema(img: FeedItemImage, *, include_caption: bool = True) -> FeedItemImageSchema:
    return FeedItemImageSchema(
        id=img.id,
        url=build_media_public_url(img.storage_key),
        mime_type=img.mime_type,
        width=img.width,
        height=img.height,
        is_primary=img.is_primary,
        position=img.position,
        caption=img.caption if include_caption else None,
    )


def _escape_like(value: str) -> str:
    """Экранирует спецсимволы LIKE/ILIKE (\\, %, _) для поиска буквальной подстроки."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _bucket_order_expr():
    return case(
        (SourceComment.selection_bucket == "top", 0),
        (SourceComment.selection_bucket == "latest", 1),
        (SourceComment.selection_bucket == "recent", 2),
        else_=3,
    )


def _load_primary_images_by_item(
    db: Session, item_ids: list[int]
) -> tuple[dict[int, FeedItemImage], bool]:
    """Загружает главное превью-изображение для каждой публикации одним запросом."""
    primary_images_by_item: dict[int, FeedItemImage] = {}
    if not item_ids or not has_table(db, "feed_item_images"):
        return primary_images_by_item, False
    has_image_caption = has_column(db, "feed_item_images", "caption")
    img_stmt = (
        select(FeedItemImage)
        .where(FeedItemImage.feed_item_id.in_(item_ids))
        .order_by(FeedItemImage.is_primary.desc(), FeedItemImage.position.asc())
    )
    if not has_image_caption:
        img_stmt = img_stmt.options(defer(FeedItemImage.caption))
    for img in db.scalars(img_stmt).all():
        if img.feed_item_id not in primary_images_by_item:
            primary_images_by_item[img.feed_item_id] = img
    return primary_images_by_item, has_image_caption


def _build_feed_card_item(
    *,
    is_cluster: bool,
    cluster_id: int | None,
    cluster_title: str | None,
    cluster_summary: str | None,
    primary_item: FeedItem,
    primary_source: Source,
    feed_items: list[tuple[FeedItem, Source, bool]],
    source_display_names: dict[int, str],
    primary_images_by_item: dict[int, FeedItemImage],
    has_image_caption: bool,
    summary_fallback_length: int,
) -> FeedItemListItem:
    """Формирует схему карточки ленты (для REST-ответа и SSE-события card_ready)."""
    if is_cluster:
        for f_item, src, is_prim in feed_items:
            if is_prim:
                primary_item = f_item
                primary_source = src
                break

    preview_img_model = primary_images_by_item.get(primary_item.id)
    if preview_img_model is None and is_cluster:
        for f_item, _, _ in feed_items:
            candidate_img = primary_images_by_item.get(f_item.id)
            if candidate_img is not None:
                preview_img_model = candidate_img
                break
    preview_image = (
        _image_to_schema(preview_img_model, include_caption=has_image_caption)
        if preview_img_model
        else None
    )

    if is_cluster and cluster_title:
        title_text = cluster_title.strip()
    else:
        title_text = (
            (primary_item.title or "").strip()
            or extract_ai_title(primary_item)
            or "Без названия"
        )

    if is_cluster and cluster_summary:
        summary_text = cluster_summary.strip()
    else:
        summary_text = primary_item.summary
        if not summary_text:
            summary_text = truncate_complete_sentences(
                primary_item.body_text or "", summary_fallback_length
            )

    seen_source_ids: set[int] = set()
    related_sources: list[SourceBrief] = []
    for _, src, _ in feed_items:
        if src.id not in seen_source_ids:
            seen_source_ids.add(src.id)
            related_sources.append(
                SourceBrief(
                    id=src.id,
                    name=source_display_names.get(src.id, src.name),
                    type=src.type,
                )
            )

    return FeedItemListItem(
        id=primary_item.id,
        title=title_text,
        summary=summary_text,
        author=primary_item.author,
        published_at=primary_item.published_at,
        source=SourceBrief(
            id=primary_source.id,
            name=source_display_names.get(primary_source.id, primary_source.name),
            type=primary_source.type,
        ),
        original_url=primary_item.original_url,
        is_cluster=is_cluster,
        cluster_id=cluster_id,
        items_count=len(feed_items),
        related_sources=related_sources,
        preview_image=preview_image,
    )


def _load_enrichment_status(kind: ContentUnitKind, unit_id: int) -> FeedItemEnrichmentStatus:
    """Читает статус фонового обогащения из Redis, безопасно откатываясь к idle."""
    raw = get_enrichment_status(kind, unit_id)
    try:
        return FeedItemEnrichmentStatus(
            media=raw.get("media", "idle"),  # type: ignore[arg-type]
            opinion=raw.get("opinion", "idle"),  # type: ignore[arg-type]
        )
    except ValidationError:
        logger.warning(
            "Некорректный статус обогащения Redis для %s:%s: %r",
            kind,
            unit_id,
            raw,
        )
        return FeedItemEnrichmentStatus()


class FeedService:
    def __init__(self, db: Session):
        self.db = db

    def get_user_feed(
        self,
        user_id: int,
        source_type: SourceType | list[SourceType] | None = None,
        topic: str | None = None,
        limit: int = 20,
        offset: int = 0,
        summary_fallback_length: int = 250,
        *,
        q: str | None = None,
        source_ids: list[int] | None = None,
    ) -> PaginatedFeedResponse:
        """
        Formulate a user-specific news feed:
        1. Select feed items from sources subscribed by the user (UserSource.enabled = true).
        2. Optional filter by source_type (e.g. habr, reddit, telegram, youtube).
        3. Optional topic/tag filter (searches title, body, summary, raw_payload tags/hubs).
        4. Group publications of the same story (ContentCluster) into a single card.
        5. Rank cards by relevance (user_item_scores), importance, and freshness.
        6. Return original title/summary/source or cluster-aggregated card.
        """
        require_user(self.db, user_id)
        has_display_name = has_column(self.db, "user_sources", "display_name")
        us_alias = aliased(UserSource) if has_display_name else None
        source_name_expr = (
            func.coalesce(us_alias.display_name, Source.name)
            if us_alias is not None
            else Source.name
        )
        # Base query joining FeedItem, Source, and UserSource
        columns = [
            FeedItem,
            Source,
            ClusterItem.cluster_id,
            ClusterItem.is_primary,
            ContentCluster.title.label("cluster_title"),
            ContentCluster.summary.label("cluster_summary"),
            ContentCluster.importance_score.label("cluster_importance_score"),
        ]
        if us_alias is not None:
            columns.append(source_name_expr.label("source_display_name"))

        base_query = select(*columns).join(Source, FeedItem.source_id == Source.id)
        if us_alias is not None:
            base_query = base_query.outerjoin(
                us_alias,
                and_(us_alias.user_id == user_id, us_alias.source_id == Source.id),
            )
        base_query = (
            base_query.outerjoin(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
            .outerjoin(ContentCluster, ContentCluster.id == ClusterItem.cluster_id)
            .where(feed_item_visible(user_id), content_unit_has_summary())
        )

        if source_type:
            if isinstance(source_type, list):
                base_query = base_query.where(Source.type.in_(source_type))
            else:
                base_query = base_query.where(Source.type == source_type)

        if source_ids:
            base_query = base_query.where(Source.id.in_(source_ids))

        if q and q.strip():
            search_pattern = f"%{_escape_like(q.strip())}%"
            search_filter = or_(
                FeedItem.title.ilike(search_pattern, escape="\\"),
                FeedItem.summary.ilike(search_pattern, escape="\\"),
                FeedItem.body_text.ilike(search_pattern, escape="\\"),
                ContentCluster.title.ilike(search_pattern, escape="\\"),
                ContentCluster.summary.ilike(search_pattern, escape="\\"),
                source_name_expr.ilike(search_pattern, escape="\\"),
            )
            base_query = base_query.where(search_filter)

        if topic and topic.strip():
            clean_topic = topic.strip()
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

        # Order candidates chronologically
        ordered_query = base_query.order_by(
            FeedItem.published_at.desc().nulls_last(),
            FeedItem.collected_at.desc(),
            FeedItem.id.desc(),
        )

        all_matching_rows = self.db.execute(ordered_query).all()

        # Group multiple publications of the same cluster into a single story
        # Key: ("cluster", cluster_id) or ("item", feed_item_id)
        cards: list[dict] = []
        cluster_index_map: dict[int, int] = {}
        source_display_names: dict[int, str] = {}

        for row in all_matching_rows:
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
                if cluster_id in cluster_index_map:
                    # Append secondary publication to existing cluster card
                    card = cards[cluster_index_map[cluster_id]]
                    card["feed_items"].append((feed_item, source, bool(is_primary)))
                    if is_primary:
                        card["primary_item"] = feed_item
                        card["primary_source"] = source
                else:
                    cluster_index_map[cluster_id] = len(cards)
                    cards.append(
                        {
                            "is_cluster": True,
                            "cluster_id": cluster_id,
                            "cluster_title": cluster_title,
                            "cluster_summary": cluster_summary,
                            "cluster_importance": cluster_importance,
                            "primary_item": feed_item,
                            "primary_source": source,
                            "feed_items": [(feed_item, source, bool(is_primary))],
                        }
                    )
            else:
                cards.append(
                    {
                        "is_cluster": False,
                        "cluster_id": None,
                        "cluster_title": None,
                        "cluster_summary": None,
                        "cluster_importance": None,
                        "primary_item": feed_item,
                        "primary_source": source,
                        "feed_items": [(feed_item, source, False)],
                    }
                )

        # Load user_item_scores for candidate items and clusters
        candidate_feed_ids = [row[0].id for row in all_matching_rows]
        candidate_cluster_ids = [row[2] for row in all_matching_rows if row[2] is not None]

        user_scores_by_feed: dict[int, float] = {}
        user_scores_by_cluster: dict[int, float] = {}

        if candidate_feed_ids or candidate_cluster_ids:
            score_filters = []
            if candidate_feed_ids:
                score_filters.append(UserItemScore.feed_item_id.in_(candidate_feed_ids))
            if candidate_cluster_ids:
                score_filters.append(UserItemScore.cluster_id.in_(candidate_cluster_ids))

            scores_query = select(UserItemScore).where(
                UserItemScore.user_id == user_id,
                or_(*score_filters),
            )
            for sc in self.db.execute(scores_query).scalars().all():
                if sc.feed_item_id and sc.relevance_score is not None:
                    user_scores_by_feed[sc.feed_item_id] = sc.relevance_score
                if sc.cluster_id and sc.relevance_score is not None:
                    user_scores_by_cluster[sc.cluster_id] = sc.relevance_score

        now = datetime.now(UTC)

        # Compute rank_score for each card and sort: rank_score DESC, published_at DESC, id DESC
        for card in cards:
            # If it's a cluster, ensure primary_item is properly resolved
            if card["is_cluster"]:
                for f_item, src, is_prim in card["feed_items"]:
                    if is_prim:
                        card["primary_item"] = f_item
                        card["primary_source"] = src
                        break

            rank = calculate_card_rank(
                is_cluster=card["is_cluster"],
                cluster_id=card["cluster_id"],
                primary_item=card["primary_item"],
                feed_items=card["feed_items"],
                cluster_importance=card.get("cluster_importance"),
                user_scores_by_feed=user_scores_by_feed,
                user_scores_by_cluster=user_scores_by_cluster,
                now=now,
            )
            card["rank_score"] = rank

        # Sort cards: highest rank first; break ties by publication time and ID
        def _card_sort_key(c: dict) -> tuple:
            p_item = c["primary_item"]
            pub = p_item.published_at or p_item.collected_at or datetime.min
            return (c["rank_score"], pub, p_item.id)

        cards.sort(key=_card_sort_key, reverse=True)

        total_cards = len(cards)
        paginated_cards = cards[offset : offset + limit]

        # Загружаем превью-изображения для всех публикаций на текущей странице одним запросом
        page_item_ids: list[int] = [
            f_item.id
            for card in paginated_cards
            for f_item, _, _ in card["feed_items"]
        ]
        primary_images_by_item, has_image_caption = _load_primary_images_by_item(
            self.db, page_item_ids
        )

        feed_items: list[FeedItemListItem] = [
            _build_feed_card_item(
                is_cluster=card["is_cluster"],
                cluster_id=card["cluster_id"],
                cluster_title=card["cluster_title"],
                cluster_summary=card["cluster_summary"],
                primary_item=card["primary_item"],
                primary_source=card["primary_source"],
                feed_items=card["feed_items"],
                source_display_names=source_display_names,
                primary_images_by_item=primary_images_by_item,
                has_image_caption=has_image_caption,
                summary_fallback_length=summary_fallback_length,
            )
            for card in paginated_cards
        ]

        return PaginatedFeedResponse(
            items=feed_items,
            total=total_cards,
            limit=limit,
            offset=offset,
        )

    def get_feed_item_detail(self, user_id: int, item_id: int) -> FeedItemDetail | None:
        """Retrieve details for an item (or its cluster if it belongs to one)."""
        require_user(self.db, user_id)
        has_display_name = has_column(self.db, "user_sources", "display_name")
        us_alias = aliased(UserSource) if has_display_name else None
        source_name_expr = (
            func.coalesce(us_alias.display_name, Source.name)
            if us_alias is not None
            else Source.name
        )
        detail_cols = [FeedItem, Source, ClusterItem.cluster_id, ContentCluster]
        if us_alias is not None:
            detail_cols.append(source_name_expr.label("source_display_name"))
        query = select(*detail_cols).join(Source, FeedItem.source_id == Source.id)
        if us_alias is not None:
            query = query.outerjoin(
                us_alias,
                and_(us_alias.user_id == user_id, us_alias.source_id == Source.id),
            )
        query = (
            query.outerjoin(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
            .outerjoin(ContentCluster, ContentCluster.id == ClusterItem.cluster_id)
            .where(feed_item_visible(user_id), content_unit_has_summary(), FeedItem.id == item_id)
        )
        row = self.db.execute(query).first()
        if not row:
            return None

        if has_display_name:
            feed_item, source, cluster_id, cluster, source_display_name = row
            effective_source_name = source_display_name or source.name
        else:
            feed_item, source, cluster_id, cluster = row
            effective_source_name = source.name

        # Extract tags/hubs from raw_payload if available
        tags: list[str] = []
        if feed_item.raw_payload and isinstance(feed_item.raw_payload, dict):
            tags.extend(feed_item.raw_payload.get("tags") or [])
            tags.extend(feed_item.raw_payload.get("hubs") or [])

        # Related items if part of a cluster
        related_items: list[FeedItemListItem] = []
        is_cluster = False
        items_count = 1
        title = (
            (feed_item.title or "").strip()
            or extract_ai_title(feed_item)
            or "Без названия"
        )
        summary = feed_item.summary

        if cluster_id is not None:
            is_cluster = True
            if cluster:
                cluster_title = (cluster.title or "").strip() or extract_ai_title(cluster)
                if cluster_title:
                    title = cluster_title
            if cluster and cluster.summary:
                summary = cluster.summary

            # Load all member items of this cluster for this user
            member_cols = [FeedItem, Source]
            if has_display_name:
                member_cols.append(source_name_expr.label("source_display_name"))
            cluster_members_query = (
                select(*member_cols)
                .join(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
                .join(Source, FeedItem.source_id == Source.id)
            )
            if us_alias is not None:
                cluster_members_query = cluster_members_query.outerjoin(
                    us_alias,
                    and_(us_alias.user_id == user_id, us_alias.source_id == Source.id),
                )
            cluster_members_query = cluster_members_query.where(
                ClusterItem.cluster_id == cluster_id,
                feed_item_visible(user_id),
            ).order_by(
                ClusterItem.is_primary.desc(),
                FeedItem.published_at.desc().nulls_last(),
            )
            member_raw_rows = self.db.execute(cluster_members_query).all()
            member_rows = [(m_row[0], m_row[1]) for m_row in member_raw_rows]
            items_count = len(member_rows)
            for m_row in member_raw_rows:
                m_item, m_src = m_row[0], m_row[1]
                m_src_name = (m_row[2] or m_src.name) if has_display_name else m_src.name
                m_summary = m_item.summary or truncate_complete_sentences(
                    m_item.body_text or "", 250
                )
                related_items.append(
                    FeedItemListItem(
                        id=m_item.id,
                        title=(
                            (m_item.title or "").strip()
                            or extract_ai_title(m_item)
                            or "Без названия"
                        ),
                        summary=m_summary,
                        author=m_item.author,
                        published_at=m_item.published_at,
                        source=SourceBrief(
                            id=m_src.id,
                            name=m_src_name,
                            type=m_src.type,
                        ),
                        original_url=m_item.original_url,
                        is_cluster=False,
                        cluster_id=cluster_id,
                        items_count=1,
                    )
                )

        # Изображения, «Мнение общества» и комментарии (строго из БД, без внешних вызовов)
        has_images_table = has_table(self.db, "feed_item_images")
        has_image_caption = has_images_table and has_column(self.db, "feed_item_images", "caption")
        has_opinion_table = has_table(self.db, "community_opinion_summaries")
        has_comments_table = has_table(self.db, "source_comments")

        if is_cluster and cluster_id is not None:
            member_ids = [m_item.id for m_item, _ in member_rows] or [feed_item.id]
            member_order = {mid: idx for idx, mid in enumerate(member_ids)}
            if has_images_table:
                img_stmt = (
                    select(FeedItemImage)
                    .where(FeedItemImage.feed_item_id.in_(member_ids))
                    .order_by(FeedItemImage.position.asc())
                )
                if not has_image_caption:
                    img_stmt = img_stmt.options(defer(FeedItemImage.caption))
                raw_images = self.db.scalars(img_stmt).all()
            else:
                raw_images = []
            raw_images.sort(
                key=lambda img: (member_order.get(img.feed_item_id, 999999), img.position)
            )
            seen_hashes: set[str] = set()
            deduped_images: list[FeedItemImageSchema] = []
            for img in raw_images:
                if img.sha256:
                    if img.sha256 in seen_hashes:
                        continue
                    seen_hashes.add(img.sha256)
                deduped_images.append(_image_to_schema(img, include_caption=has_image_caption))
            images_payload = deduped_images

            opinion_row = (
                self.db.scalar(
                    select(CommunityOpinionSummary).where(
                        CommunityOpinionSummary.target_kind == "cluster",
                        CommunityOpinionSummary.cluster_id == cluster_id,
                    )
                )
                if has_opinion_table
                else None
            )
            comment_item_ids = member_ids
        else:
            if has_images_table:
                img_stmt = (
                    select(FeedItemImage)
                    .where(FeedItemImage.feed_item_id == feed_item.id)
                    .order_by(FeedItemImage.is_primary.desc(), FeedItemImage.position.asc())
                )
                if not has_image_caption:
                    img_stmt = img_stmt.options(defer(FeedItemImage.caption))
                raw_images = self.db.scalars(img_stmt).all()
            else:
                raw_images = []
            images_payload = [
                _image_to_schema(img, include_caption=has_image_caption) for img in raw_images
            ]

            opinion_row = (
                self.db.scalar(
                    select(CommunityOpinionSummary).where(
                        CommunityOpinionSummary.target_kind == "feed_item",
                        CommunityOpinionSummary.feed_item_id == feed_item.id,
                    )
                )
                if has_opinion_table
                else None
            )
            comment_item_ids = [feed_item.id]

        community_opinion = (
            CommunityOpinionSchema(
                summary=opinion_row.summary_text,
                comment_count=opinion_row.comment_count,
                generated_at=opinion_row.generated_at,
            )
            if opinion_row is not None
            else None
        )

        comment_rows = (
            self.db.scalars(
                select(SourceComment)
                .where(SourceComment.feed_item_id.in_(comment_item_ids))
                .order_by(
                    _bucket_order_expr(),
                    SourceComment.score.desc().nulls_last(),
                    SourceComment.published_at.desc().nulls_last(),
                    SourceComment.id.asc(),
                )
            ).all()
            if has_comments_table
            else []
        )
        comments_payload = [
            SourceCommentSchema(
                id=c.id,
                external_id=c.external_id,
                parent_external_id=c.parent_external_id,
                reply_depth=c.reply_depth,
                author_label=c.author_label,
                body_text=c.body_text,
                score=c.score,
                selection_bucket=c.selection_bucket,
                published_at=c.published_at,
            )
            for c in comment_rows
        ]

        deep_summary = extract_deep_summary(
            cluster if (is_cluster and cluster is not None) else feed_item
        )
        enrichment_kind: ContentUnitKind = (
            "cluster" if (is_cluster and cluster_id is not None) else "feed_item"
        )
        enrichment_unit_id = (
            cluster_id if (is_cluster and cluster_id is not None) else feed_item.id
        )
        enrichment = _load_enrichment_status(enrichment_kind, enrichment_unit_id)

        return FeedItemDetail(
            id=feed_item.id,
            title=title,
            summary=summary,
            deep_summary=deep_summary,
            body_text=feed_item.body_text,
            author=feed_item.author,
            published_at=feed_item.published_at,
            original_url=feed_item.original_url,
            source=SourceBrief(
                id=source.id,
                name=effective_source_name,
                type=source.type,
            ),
            tags=list(dict.fromkeys(tags)),
            extracted_entities=feed_item.extracted_entities,
            is_cluster=is_cluster,
            cluster_id=cluster_id,
            items_count=items_count,
            related_items=related_items,
            images=images_payload,
            community_opinion=community_opinion,
            comments=comments_payload,
            enrichment=enrichment,
        )


def serialize_feed_card_for_user(
    session: Session,
    user_id: int,
    item_id: int,
    summary_fallback_length: int = 250,
) -> dict[str, Any] | None:
    """Сериализует видимую пользователю карточку ленты в JSON-словарь FeedItemListItem."""
    has_display_name = has_column(session, "user_sources", "display_name")
    us_alias = aliased(UserSource) if has_display_name else None
    source_name_expr = (
        func.coalesce(us_alias.display_name, Source.name)
        if us_alias is not None
        else Source.name
    )

    cols = [FeedItem, Source, ClusterItem.cluster_id, ClusterItem.is_primary, ContentCluster]
    if us_alias is not None:
        cols.append(source_name_expr.label("source_display_name"))

    stmt = select(*cols).join(Source, FeedItem.source_id == Source.id)
    if us_alias is not None:
        stmt = stmt.outerjoin(
            us_alias,
            and_(us_alias.user_id == user_id, us_alias.source_id == Source.id),
        )
    stmt = (
        stmt.outerjoin(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
        .outerjoin(ContentCluster, ContentCluster.id == ClusterItem.cluster_id)
        .where(feed_item_visible(user_id), FeedItem.id == item_id)
    )
    row = session.execute(stmt).first()
    if row is None:
        return None

    source_display_names: dict[int, str] = {}
    if has_display_name:
        feed_item, source, cluster_id, is_primary, cluster, source_display_name = row
        source_display_names[source.id] = source_display_name or source.name
    else:
        feed_item, source, cluster_id, is_primary, cluster = row
        source_display_names[source.id] = source.name

    is_cluster = cluster_id is not None
    member_entries: list[tuple[FeedItem, Source, bool]] = [
        (feed_item, source, bool(is_primary) if is_cluster else False)
    ]
    if is_cluster:
        member_cols = [FeedItem, Source, ClusterItem.is_primary]
        if us_alias is not None:
            member_cols.append(source_name_expr.label("source_display_name"))
        members_stmt = (
            select(*member_cols)
            .join(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
            .join(Source, FeedItem.source_id == Source.id)
        )
        if us_alias is not None:
            members_stmt = members_stmt.outerjoin(
                us_alias,
                and_(us_alias.user_id == user_id, us_alias.source_id == Source.id),
            )
        members_stmt = members_stmt.where(
            ClusterItem.cluster_id == cluster_id,
            feed_item_visible(user_id),
        ).order_by(
            ClusterItem.is_primary.desc(),
            FeedItem.published_at.desc().nulls_last(),
            FeedItem.id.desc(),
        )
        member_rows = session.execute(members_stmt).all()
        if member_rows:
            member_entries = []
            for m_row in member_rows:
                if has_display_name:
                    m_item, m_src, m_is_prim, m_src_name = m_row
                    source_display_names[m_src.id] = m_src_name or m_src.name
                else:
                    m_item, m_src, m_is_prim = m_row
                    source_display_names[m_src.id] = m_src.name
                member_entries.append((m_item, m_src, bool(m_is_prim)))

    primary_item, primary_source, _ = member_entries[0]
    member_ids = [m_item.id for m_item, _, _ in member_entries]
    primary_images_by_item, has_image_caption = _load_primary_images_by_item(session, member_ids)

    card = _build_feed_card_item(
        is_cluster=is_cluster,
        cluster_id=cluster_id,
        cluster_title=cluster.title if cluster is not None else None,
        cluster_summary=cluster.summary if cluster is not None else None,
        primary_item=primary_item,
        primary_source=primary_source,
        feed_items=member_entries,
        source_display_names=source_display_names,
        primary_images_by_item=primary_images_by_item,
        has_image_caption=has_image_caption,
        summary_fallback_length=summary_fallback_length,
    )
    return card.model_dump(mode="json")


def get_visible_item_event_targets(
    session: Session,
    user_id: int,
    item_id: int,
) -> list[tuple[ContentUnitKind, int]] | None:
    """Возвращает цели Pub/Sub-событий обогащения для видимой публикации или None."""
    stmt = (
        select(FeedItem.id, ClusterItem.cluster_id)
        .outerjoin(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
        .where(feed_item_visible(user_id), FeedItem.id == item_id)
    )
    row = session.execute(stmt).first()
    if row is None:
        return None
    found_item_id, cluster_id = row
    targets: list[tuple[ContentUnitKind, int]] = [("feed_item", found_item_id)]
    if cluster_id is not None:
        targets.append(("cluster", cluster_id))
    return targets
