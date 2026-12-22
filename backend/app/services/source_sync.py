"""Synchronize each subscribed source once into shared feed_items."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.connectors.base import RawComment, RawImageCandidate
from app.connectors.habr.client import HabrClient
from app.connectors.reddit.client import RedditClient, extract_reddit_image_urls
from app.connectors.telegram.client import TelegramConnector
from app.connectors.telegram.errors import TelegramNonChannelError
from app.connectors.youtube import DEFAULT_LIMIT, YouTubeConnector
from app.connectors.youtube.parser import fetch_youtube_comments
from app.connectors.youtube.persist import persist_fetch
from app.core.config import get_settings
from app.db.introspect import has_column
from app.db.session import get_engine
from app.models.enums import SourceType
from app.models.feed_item import FeedItem
from app.models.source import Source
from app.models.user_source import UserSource
from app.processing.telegram import map_channel
from app.services.comments import upsert_item_comments
from app.services.habr import HabrService
from app.services.media import ingest_item_images
from app.services.reddit import sync_reddit
from app.services.source_parsing import is_supported_habr_rss_url
from app.services.telegram import sync_telegram_channel

logger = logging.getLogger(__name__)

DEFAULT_MEDIA_COMMENTS_BATCH_LIMIT = 20
_NON_CHANNEL_ERROR_MESSAGE = (
    "Telegram-источник не является каналом "
    "(личные аккаунты, боты и группы не поддерживаются)."
)


@dataclass(frozen=True)
class SourceSyncResult:
    source_id: int
    source_type: str
    status: str
    fetched: int = 0
    saved: int = 0
    inserted: int | None = None
    updated: int | None = None
    reason: str | None = None


def _session_factory(factory: sessionmaker[Session] | None) -> sessionmaker[Session]:
    return factory if factory is not None else sessionmaker(bind=get_engine())


def _update_source_health(
    factory: sessionmaker[Session],
    source_id: int,
    *,
    sync_status: str,
    last_error: str | None,
) -> None:
    """Persist source sync health when the target schema includes those columns."""
    if not isinstance(factory, sessionmaker):
        return
    try:
        with factory() as session:
            if not has_column(session, "sources", "sync_status") or not has_column(
                session, "sources", "last_error"
            ):
                return
            session.execute(
                update(Source)
                .where(Source.id == source_id)
                .values(sync_status=sync_status, last_error=last_error)
            )
            session.commit()
    except Exception as exc:
        logger.debug(
            "Не удалось обновить статус синхронизации для source_id=%s: %s",
            source_id,
            type(exc).__name__,
        )


async def sync_source(
    source_id: int,
    *,
    session_factory: sessionmaker[Session] | None = None,
    limit: int | None = None,
) -> SourceSyncResult:
    """Run the existing collector service for one catalog source."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")
    factory = _session_factory(session_factory)
    with factory() as session:
        source = session.get(Source, source_id)
        if source is None:
            raise ValueError(f"Unknown source: {source_id}")
        source_type = source.type
        url = source.canonical_url
        external_id = source.external_id

    batch_limit = limit if limit is not None else DEFAULT_MEDIA_COMMENTS_BATCH_LIMIT
    try:
        if source_type is SourceType.YOUTUBE:
            # HTTP-запросы (RSS и субтитры) идут вне пишущей транзакции: кэш
            # расшифровок читается в отдельных коротких сессиях фабрики.
            fetch = YouTubeConnector().fetch(
                url, limit=limit or DEFAULT_LIMIT, session_factory=factory
            )
            with factory() as session:
                source = session.get(Source, source_id)
                stats = persist_fetch(session, fetch, source=source)
                session.commit()
            await _collect_media_and_comments_for_source(
                factory,
                source_id=source_id,
                source_type=source_type,
                batch_limit=batch_limit,
            )
            _update_source_health(factory, source_id, sync_status="active", last_error=None)
            return SourceSyncResult(
                source_id, source_type.value, "collected" if fetch.items else "empty",
                fetched=len(fetch.items), saved=stats.inserted + stats.updated,
                inserted=stats.inserted, updated=stats.updated,
            )

        if source_type is SourceType.HABR:
            if not is_supported_habr_rss_url(url):
                return SourceSyncResult(
                    source_id, source_type.value, "skipped", reason="unsupported Habr URL"
                )
            with factory() as session:
                stats = await HabrService(session).sync_publications(
                    limit=limit, source_id=source_id, rss_url=url
                )
            await _collect_media_and_comments_for_source(
                factory,
                source_id=source_id,
                source_type=source_type,
                batch_limit=batch_limit,
            )
            _update_source_health(factory, source_id, sync_status="active", last_error=None)
            return SourceSyncResult(
                source_id, source_type.value, "collected" if stats.fetched else "empty",
                fetched=stats.fetched, saved=stats.saved, inserted=stats.saved, updated=0,
            )

        if source_type is SourceType.REDDIT:
            if not external_id:
                return SourceSyncResult(
                    source_id, source_type.value, "skipped", reason="missing subreddit"
                )
            stats = sync_reddit(factory, external_id, limit=limit)
            await _collect_media_and_comments_for_source(
                factory,
                source_id=source_id,
                source_type=source_type,
                batch_limit=batch_limit,
            )
            _update_source_health(factory, source_id, sync_status="active", last_error=None)
            return SourceSyncResult(
                source_id, source_type.value, "collected" if stats.fetched else "empty",
                fetched=stats.fetched, saved=stats.saved, inserted=stats.saved, updated=0,
            )

        if source_type is SourceType.TELEGRAM:
            async with TelegramConnector() as connector:
                channel = await connector.resolve_channel(url)
                channel_values = map_channel(channel)
                if external_id is None:
                    with factory.begin() as session:
                        source = session.get(Source, source_id, with_for_update=True)
                        if source.external_id is None:
                            source.external_id = channel_values["external_id"]
                            source.canonical_url = channel_values["canonical_url"]
                            source.name = channel_values["name"]
                        external_id = source.external_id
                if external_id != channel_values["external_id"]:
                    return SourceSyncResult(
                        source_id, source_type.value, "failed", reason="Telegram source ID mismatch"
                    )
                fetched, _cursor = await sync_telegram_channel(
                    channel, connector, factory, limit=limit
                )
                await _collect_media_and_comments_for_source(
                    factory,
                    source_id=source_id,
                    source_type=source_type,
                    telegram_connector=connector,
                    telegram_channel=channel,
                    batch_limit=batch_limit,
                )
            # Telegram's existing service returns upsert count, not an insert/update split.
            _update_source_health(factory, source_id, sync_status="active", last_error=None)
            return SourceSyncResult(
                source_id, source_type.value, "collected" if fetched else "empty",
                fetched=fetched, saved=fetched,
            )

        return SourceSyncResult(
            source_id, source_type.value, "skipped", reason="unsupported source type"
        )
    except TelegramNonChannelError:
        logger.warning("Source %s rejected as non-channel Telegram target", source_id)
        _update_source_health(
            factory, source_id, sync_status="error", last_error=_NON_CHANNEL_ERROR_MESSAGE
        )
        return SourceSyncResult(source_id, source_type.value, "failed", reason="non_channel")
    except Exception as exc:
        logger.exception("Source %s sync failed", source_id)
        _update_source_health(
            factory, source_id, sync_status="error", last_error=type(exc).__name__
        )
        return SourceSyncResult(source_id, source_type.value, "failed", reason=type(exc).__name__)


async def sync_active_sources(
    *,
    session_factory: sessionmaker[Session] | None = None,
    limit: int | None = None,
) -> list[SourceSyncResult]:
    """Sync DISTINCT sources with at least one enabled user link, once per run."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")
    factory = _session_factory(session_factory)
    with factory() as session:
        source_ids = session.scalars(
            select(Source.id)
            .join(UserSource, UserSource.source_id == Source.id)
            .where(UserSource.enabled.is_(True))
            .distinct()
            .order_by(Source.id)
        ).all()
    return await sync_sources(source_ids, session_factory=factory, limit=limit)


async def sync_sources(
    source_ids: Iterable[int],
    *,
    session_factory: sessionmaker[Session] | None = None,
    limit: int | None = None,
) -> list[SourceSyncResult]:
    """Sync each requested source once through the shared dispatcher."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")
    factory = _session_factory(session_factory)
    return [
        await sync_source(source_id, session_factory=factory, limit=limit)
        for source_id in sorted(set(source_ids))
    ]


async def _collect_media_and_comments_for_source(
    factory: sessionmaker[Session],
    *,
    source_id: int,
    source_type: SourceType,
    telegram_connector: TelegramConnector | None = None,
    telegram_channel: object | None = None,
    batch_limit: int = DEFAULT_MEDIA_COMMENTS_BATCH_LIMIT,
) -> None:
    """Best-effort первичный сбор изображений и комментариев для новых публикаций источника."""
    if not isinstance(factory, sessionmaker):
        return
    try:
        with factory() as session:
            if not hasattr(session, "scalars"):
                return
            items = list(
                session.scalars(
                    select(FeedItem)
                    .where(
                        FeedItem.source_id == source_id,
                        FeedItem.last_comments_synced_at.is_(None),
                    )
                    .order_by(FeedItem.id.desc())
                    .limit(batch_limit)
                ).all()
            )
            snapshots = [
                (item.id, item.external_id, item.raw_payload or {}, item.body_text or "")
                for item in items
            ]
    except Exception as exc:
        logger.debug(
            "Пропуск первичного сбора медиа/комментариев для source_id=%s: %s", source_id, exc
        )
        return

    if not snapshots:
        return

    settings = get_settings()
    yt_api_key = settings.youtube_api_key.get_secret_value()

    for item_id, ext_id, payload, body_text in snapshots:
        image_candidates: list[RawImageCandidate] = []
        raw_comments: list[RawComment] = []

        try:
            if source_type is SourceType.YOUTUBE:
                thumb = payload.get("thumbnail_url") if isinstance(payload, dict) else None
                if isinstance(thumb, str) and thumb:
                    image_candidates = [RawImageCandidate(source_url=thumb)]
                if yt_api_key:
                    raw_comments = fetch_youtube_comments(ext_id, api_key=yt_api_key)

            elif source_type is SourceType.HABR:
                urls = HabrClient.extract_image_urls(payload if isinstance(payload, dict) else None)
                image_candidates = [RawImageCandidate(source_url=u) for u in urls]
                raw_comments = await HabrClient().get_article_comments(ext_id)

            elif source_type is SourceType.REDDIT:
                urls = extract_reddit_image_urls(payload if isinstance(payload, dict) else None)
                image_candidates = [RawImageCandidate(source_url=u) for u in urls]
                with RedditClient() as rc:
                    raw_comments = rc.fetch_post_comments(ext_id)

            elif (
                source_type is SourceType.TELEGRAM
                and telegram_connector is not None
                and telegram_channel is not None
            ):
                is_eligible = bool(body_text.strip()) and not (
                    isinstance(payload, dict) and payload.get("ai_eligible") is False
                )
                if is_eligible:
                    msg_ids = payload.get("message_ids") if isinstance(payload, dict) else None
                    if not msg_ids and isinstance(payload, dict) and payload.get("message_id"):
                        msg_ids = [payload["message_id"]]
                    if isinstance(msg_ids, list) and msg_ids:
                        photos = await telegram_connector.download_post_photos(
                            telegram_channel,  # type: ignore[arg-type]
                            [int(m) for m in msg_ids],
                        )
                        image_candidates = [RawImageCandidate(raw_bytes=b) for b in photos]
                        raw_comments = await telegram_connector.fetch_post_comments(
                            telegram_channel,  # type: ignore[arg-type]
                            int(msg_ids[-1]),
                        )
                # Для legacy-постов без текста не выходим через continue, чтобы ниже
                # проставился last_comments_synced_at и они не вытесняли новые посты из batch_limit.
        except Exception as exc:
            logger.warning(
                "Ошибка первичного сбора медиа/комментариев для feed_item_id=%s (%s): %s",
                item_id,
                source_type.value,
                exc,
            )

        try:
            with factory() as session:
                if image_candidates:
                    ingest_item_images(session, feed_item_id=item_id, candidates=image_candidates)
                if raw_comments:
                    upsert_item_comments(session, feed_item_id=item_id, raw_comments=raw_comments)
                item_row = session.get(FeedItem, item_id)
                if item_row is not None:
                    item_row.last_comments_synced_at = datetime.now(UTC)
                session.commit()
        except Exception as exc:
            logger.warning(
                "Ошибка сохранения медиа/комментариев для feed_item_id=%s: %s",
                item_id,
                exc,
            )
