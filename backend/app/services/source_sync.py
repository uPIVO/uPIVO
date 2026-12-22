"""Synchronize each subscribed source once into shared feed_items."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Iterable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.connectors.base import RawComment, RawImageCandidate
from app.connectors.habr.client import HabrClient
from app.connectors.reddit.client import RedditClient, extract_reddit_image_urls
from app.connectors.telegram.client import TelegramConnector
from app.connectors.telegram.errors import TelegramConfigurationError, TelegramNonChannelError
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


@dataclass(frozen=True, slots=True)
class FeedItemEnrichmentResult:
    """Итог фонового обогащения медиа и комментариев одной публикации."""

    feed_item_id: int
    images_saved: int = 0
    comments_saved: int = 0
    media_ok: bool = True
    comments_ok: bool = True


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
    include_media_and_comments: bool = True,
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
    t_total = time.perf_counter()
    fetch_ms: float | None = None
    media_comments_ms: float | None = None

    def _log_sync(result: SourceSyncResult) -> SourceSyncResult:
        logger.info(
            "Тайминг синхронизации источника: source_id=%s type=%s status=%s "
            "fetch_ms=%s media_comments_ms=%s total_ms=%.1f saved=%s",
            result.source_id,
            result.source_type,
            result.status,
            f"{fetch_ms:.1f}" if fetch_ms is not None else "-",
            f"{media_comments_ms:.1f}" if media_comments_ms is not None else "-",
            (time.perf_counter() - t_total) * 1000,
            result.saved,
        )
        return result

    try:
        if source_type is SourceType.YOUTUBE:
            # HTTP-запросы (RSS и субтитры) идут вне пишущей транзакции: кэш
            # расшифровок читается в отдельных коротких сессиях фабрики.
            t_fetch = time.perf_counter()
            fetch = await asyncio.to_thread(
                YouTubeConnector().fetch,
                url,
                limit=limit or DEFAULT_LIMIT,
                session_factory=factory,
            )
            with factory() as session:
                source = session.get(Source, source_id)
                stats = persist_fetch(session, fetch, source=source)
                session.commit()
            fetch_ms = (time.perf_counter() - t_fetch) * 1000
            if include_media_and_comments:
                t_mc = time.perf_counter()
                await _collect_media_and_comments_for_source(
                    factory,
                    source_id=source_id,
                    source_type=source_type,
                    batch_limit=batch_limit,
                )
                media_comments_ms = (time.perf_counter() - t_mc) * 1000
            _update_source_health(factory, source_id, sync_status="active", last_error=None)
            return _log_sync(
                SourceSyncResult(
                    source_id,
                    source_type.value,
                    "collected" if fetch.items else "empty",
                    fetched=len(fetch.items),
                    saved=stats.inserted + stats.updated,
                    inserted=stats.inserted,
                    updated=stats.updated,
                )
            )

        if source_type is SourceType.HABR:
            if not is_supported_habr_rss_url(url):
                return _log_sync(
                    SourceSyncResult(
                        source_id, source_type.value, "skipped", reason="unsupported Habr URL"
                    )
                )
            t_fetch = time.perf_counter()
            with factory() as session:
                stats = await HabrService(session).sync_publications(
                    limit=limit, source_id=source_id, rss_url=url
                )
            fetch_ms = (time.perf_counter() - t_fetch) * 1000
            if include_media_and_comments:
                t_mc = time.perf_counter()
                await _collect_media_and_comments_for_source(
                    factory,
                    source_id=source_id,
                    source_type=source_type,
                    batch_limit=batch_limit,
                )
                media_comments_ms = (time.perf_counter() - t_mc) * 1000
            _update_source_health(factory, source_id, sync_status="active", last_error=None)
            return _log_sync(
                SourceSyncResult(
                    source_id,
                    source_type.value,
                    "collected" if stats.fetched else "empty",
                    fetched=stats.fetched,
                    saved=stats.saved,
                    inserted=stats.saved,
                    updated=0,
                )
            )

        if source_type is SourceType.REDDIT:
            if not external_id:
                return _log_sync(
                    SourceSyncResult(
                        source_id, source_type.value, "skipped", reason="missing subreddit"
                    )
                )
            t_fetch = time.perf_counter()
            stats = await asyncio.to_thread(sync_reddit, factory, external_id, limit=limit)
            fetch_ms = (time.perf_counter() - t_fetch) * 1000
            if include_media_and_comments:
                t_mc = time.perf_counter()
                await _collect_media_and_comments_for_source(
                    factory,
                    source_id=source_id,
                    source_type=source_type,
                    batch_limit=batch_limit,
                )
                media_comments_ms = (time.perf_counter() - t_mc) * 1000
            _update_source_health(factory, source_id, sync_status="active", last_error=None)
            return _log_sync(
                SourceSyncResult(
                    source_id,
                    source_type.value,
                    "collected" if stats.fetched else "empty",
                    fetched=stats.fetched,
                    saved=stats.saved,
                    inserted=stats.saved,
                    updated=0,
                )
            )

        if source_type is SourceType.TELEGRAM:
            t_fetch = time.perf_counter()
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
                    fetch_ms = (time.perf_counter() - t_fetch) * 1000
                    return _log_sync(
                        SourceSyncResult(
                            source_id,
                            source_type.value,
                            "failed",
                            reason="Telegram source ID mismatch",
                        )
                    )
                fetched, _cursor = await sync_telegram_channel(
                    channel, connector, factory, limit=limit
                )
                fetch_ms = (time.perf_counter() - t_fetch) * 1000
                if include_media_and_comments:
                    t_mc = time.perf_counter()
                    await _collect_media_and_comments_for_source(
                        factory,
                        source_id=source_id,
                        source_type=source_type,
                        telegram_connector=connector,
                        telegram_channel=channel,
                        batch_limit=batch_limit,
                    )
                    media_comments_ms = (time.perf_counter() - t_mc) * 1000
            # Telegram's existing service returns upsert count, not an insert/update split.
            _update_source_health(factory, source_id, sync_status="active", last_error=None)
            return _log_sync(
                SourceSyncResult(
                    source_id,
                    source_type.value,
                    "collected" if fetched else "empty",
                    fetched=fetched,
                    saved=fetched,
                )
            )

        return _log_sync(
            SourceSyncResult(
                source_id, source_type.value, "skipped", reason="unsupported source type"
            )
        )
    except TelegramNonChannelError:
        logger.warning("Source %s rejected as non-channel Telegram target", source_id)
        _update_source_health(
            factory, source_id, sync_status="error", last_error=_NON_CHANNEL_ERROR_MESSAGE
        )
        return _log_sync(
            SourceSyncResult(source_id, source_type.value, "failed", reason="non_channel")
        )
    except Exception as exc:
        logger.exception("Source %s sync failed", source_id)
        _update_source_health(
            factory, source_id, sync_status="error", last_error=type(exc).__name__
        )
        return _log_sync(
            SourceSyncResult(source_id, source_type.value, "failed", reason=type(exc).__name__)
        )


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


async def sync_sources_parallel_text_only(
    source_ids: Iterable[int],
    *,
    session_factory: sessionmaker[Session] | None = None,
    limit: int | None = None,
) -> AsyncIterator[SourceSyncResult]:
    """Параллельно синхронизировать текст источников и отдавать результаты по мере готовности."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")
    unique_ids = sorted(set(source_ids))
    if not unique_ids:
        return
    factory = _session_factory(session_factory)
    tasks = [
        asyncio.create_task(
            sync_source(
                source_id,
                session_factory=factory,
                limit=limit,
                include_media_and_comments=False,
            )
        )
        for source_id in unique_ids
    ]
    try:
        for completed in asyncio.as_completed(tasks):
            yield await completed
    finally:
        pending = [task for task in tasks if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)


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
    total_images_ms = 0.0
    total_comments_ms = 0.0
    images_saved = 0
    comments_saved = 0

    for item_id, ext_id, payload, body_text in snapshots:
        image_candidates: list[RawImageCandidate] = []
        raw_comments: list[RawComment] = []
        item_images_ms = 0.0
        item_comments_ms = 0.0
        item_images_saved = 0
        item_comments_saved = 0

        try:
            if source_type is SourceType.YOUTUBE:
                thumb = payload.get("thumbnail_url") if isinstance(payload, dict) else None
                if isinstance(thumb, str) and thumb:
                    image_candidates = [RawImageCandidate(source_url=thumb)]
                if yt_api_key:
                    t_c = time.perf_counter()
                    try:
                        raw_comments = fetch_youtube_comments(ext_id, api_key=yt_api_key)
                    finally:
                        item_comments_ms += (time.perf_counter() - t_c) * 1000

            elif source_type is SourceType.HABR:
                urls = HabrClient.extract_image_urls(payload if isinstance(payload, dict) else None)
                image_candidates = [RawImageCandidate(source_url=u) for u in urls]
                t_c = time.perf_counter()
                try:
                    raw_comments = await HabrClient().get_article_comments(ext_id)
                finally:
                    item_comments_ms += (time.perf_counter() - t_c) * 1000

            elif source_type is SourceType.REDDIT:
                urls = extract_reddit_image_urls(payload if isinstance(payload, dict) else None)
                image_candidates = [RawImageCandidate(source_url=u) for u in urls]
                t_c = time.perf_counter()
                try:
                    with RedditClient() as rc:
                        raw_comments = rc.fetch_post_comments(ext_id)
                finally:
                    item_comments_ms += (time.perf_counter() - t_c) * 1000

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
                        t_i = time.perf_counter()
                        try:
                            photos = await telegram_connector.download_post_photos(
                                telegram_channel,  # type: ignore[arg-type]
                                [int(m) for m in msg_ids],
                            )
                        finally:
                            item_images_ms += (time.perf_counter() - t_i) * 1000
                        image_candidates = [RawImageCandidate(raw_bytes=b) for b in photos]
                        t_c = time.perf_counter()
                        try:
                            raw_comments = await telegram_connector.fetch_post_comments(
                                telegram_channel,  # type: ignore[arg-type]
                                int(msg_ids[-1]),
                            )
                        finally:
                            item_comments_ms += (time.perf_counter() - t_c) * 1000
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
                    t_i = time.perf_counter()
                    try:
                        saved_images = ingest_item_images(
                            session, feed_item_id=item_id, candidates=image_candidates
                        )
                        item_images_saved = len(saved_images)
                    finally:
                        item_images_ms += (time.perf_counter() - t_i) * 1000
                if raw_comments:
                    t_c = time.perf_counter()
                    try:
                        item_comments_saved = upsert_item_comments(
                            session, feed_item_id=item_id, raw_comments=raw_comments
                        )
                    finally:
                        item_comments_ms += (time.perf_counter() - t_c) * 1000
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

        total_images_ms += item_images_ms
        total_comments_ms += item_comments_ms
        images_saved += item_images_saved
        comments_saved += item_comments_saved
        logger.info(
            "Тайминг медиа/комментариев элемента: source_id=%s type=%s item_id=%s "
            "images_ms=%.1f comments_ms=%.1f images_count=%s comments_count=%s",
            source_id,
            source_type.value,
            item_id,
            item_images_ms,
            item_comments_ms,
            item_images_saved,
            item_comments_saved,
        )

    logger.info(
        "Тайминг медиа/комментариев источника: source_id=%s type=%s items=%s "
        "images_ms=%.1f comments_ms=%.1f images_saved=%s comments_saved=%s",
        source_id,
        source_type.value,
        len(snapshots),
        total_images_ms,
        total_comments_ms,
        images_saved,
        comments_saved,
    )


def _extract_image_candidates(
    source_type: SourceType,
    payload: dict[str, object],
) -> list[RawImageCandidate]:
    if source_type is SourceType.YOUTUBE:
        thumb = payload.get("thumbnail_url")
        return [RawImageCandidate(source_url=thumb)] if isinstance(thumb, str) and thumb else []
    if source_type is SourceType.HABR:
        return [RawImageCandidate(source_url=u) for u in HabrClient.extract_image_urls(payload)]
    if source_type is SourceType.REDDIT:
        return [RawImageCandidate(source_url=u) for u in extract_reddit_image_urls(payload)]
    return []


def _fetch_reddit_comments_sync(external_id: str) -> list[RawComment]:
    with RedditClient() as rc:
        return rc.fetch_post_comments(external_id)


def _persist_item_images_sync(
    factory: sessionmaker[Session],
    feed_item_id: int,
    candidates: list[RawImageCandidate],
) -> int:
    with factory() as session:
        saved = ingest_item_images(session, feed_item_id=feed_item_id, candidates=candidates)
        session.commit()
        return len(saved)


def _extract_telegram_message_ids(payload: dict[str, object]) -> list[int]:
    raw_ids = payload.get("message_ids")
    if not raw_ids and payload.get("message_id") is not None:
        raw_ids = [payload["message_id"]]
    if not isinstance(raw_ids, list) or not raw_ids:
        return []
    result: list[int] = []
    for raw_id in raw_ids:
        if isinstance(raw_id, bool):
            logger.warning("Некорректный message_id в raw_payload Telegram: %r", raw_id)
            return []
        if isinstance(raw_id, int):
            result.append(raw_id)
            continue
        if isinstance(raw_id, str):
            try:
                result.append(int(raw_id))
            except ValueError:
                logger.warning("Некорректный message_id в raw_payload Telegram: %r", raw_id)
                return []
            continue
        logger.warning("Некорректный message_id в raw_payload Telegram: %r", raw_id)
        return []
    return result


async def enrich_feed_item_media_and_comments(
    session_factory: sessionmaker[Session],
    feed_item_id: int,
    *,
    telegram_connector: TelegramConnector | None = None,
    telegram_channel: object | None = None,
) -> FeedItemEnrichmentResult:
    """Фоновое обогащение одной публикации: медиа и ограниченный сбор комментариев.

    Синхронные вызовы YouTube/Reddit и скачивание изображений выносятся в
    ``asyncio.to_thread``, а ``FeedItem.processing_status`` никогда не меняется.
    """
    factory = _session_factory(session_factory)
    with factory() as session:
        item = session.get(FeedItem, feed_item_id)
        if item is None:
            logger.warning(
                "Пропуск фонового обогащения: feed_item_id=%s не найден", feed_item_id
            )
            return FeedItemEnrichmentResult(
                feed_item_id=feed_item_id, media_ok=False, comments_ok=False
            )
        source = session.get(Source, item.source_id)
        if source is None:
            logger.warning(
                "Пропуск фонового обогащения: source_id=%s не найден для feed_item_id=%s",
                item.source_id,
                feed_item_id,
            )
            return FeedItemEnrichmentResult(
                feed_item_id=feed_item_id, media_ok=False, comments_ok=False
            )
        source_id = source.id
        source_type = source.type
        source_url = source.canonical_url
        source_external_id = source.external_id
        ext_id = item.external_id
        payload: dict[str, object] = (
            dict(item.raw_payload) if isinstance(item.raw_payload, dict) else {}
        )

    settings = get_settings()
    yt_api_key = settings.youtube_api_key.get_secret_value()
    image_candidates: list[RawImageCandidate] = []
    raw_comments: list[RawComment] = []
    media_ok = True
    comments_ok = True
    images_saved = 0
    comments_saved = 0
    images_ms = 0.0
    comments_ms = 0.0

    async with AsyncExitStack() as stack:
        tg_connector = telegram_connector
        tg_channel = telegram_channel
        tg_msg_ids: list[int] = []
        tg_ready = False

        if source_type is SourceType.TELEGRAM:
            tg_msg_ids = _extract_telegram_message_ids(payload)
            if not tg_msg_ids:
                media_ok = False
                comments_ok = False
                logger.warning(
                    "Пропуск фонового обогащения Telegram: отсутствуют message_ids "
                    "для feed_item_id=%s",
                    feed_item_id,
                )
            else:
                try:
                    if tg_connector is None:
                        tg_connector = await stack.enter_async_context(TelegramConnector())
                    if tg_channel is None:
                        channel_ref = source_url or source_external_id
                        if not channel_ref:
                            raise ValueError(
                                "Отсутствует canonical_url/external_id канала Telegram"
                            )
                        tg_channel = await tg_connector.resolve_channel(channel_ref)
                    tg_ready = True
                except TelegramNonChannelError:
                    media_ok = False
                    comments_ok = False
                    _update_source_health(
                        factory,
                        source_id,
                        sync_status="error",
                        last_error=_NON_CHANNEL_ERROR_MESSAGE,
                    )
                    logger.warning(
                        "Пропуск фонового обогащения Telegram: source_id=%s не является каналом",
                        source_id,
                    )
                except TelegramConfigurationError as exc:
                    media_ok = False
                    comments_ok = False
                    logger.warning(
                        "Telegram не настроен для фонового обогащения feed_item_id=%s: %s",
                        feed_item_id,
                        exc,
                    )
                except Exception as exc:
                    media_ok = False
                    comments_ok = False
                    logger.warning(
                        "Ошибка подключения/разрешения канала Telegram для feed_item_id=%s: %s",
                        feed_item_id,
                        exc,
                    )

        # 1. Подготовка кандидатов изображений (вне транзакции БД).
        if source_type is SourceType.TELEGRAM:
            if tg_ready and tg_connector is not None and tg_channel is not None:
                t_i = time.perf_counter()
                try:
                    photos = await tg_connector.download_post_photos(
                        tg_channel,  # type: ignore[arg-type]
                        tg_msg_ids,
                    )
                    image_candidates = [RawImageCandidate(raw_bytes=b) for b in photos]
                except Exception as exc:
                    media_ok = False
                    logger.warning(
                        "Ошибка загрузки фото Telegram для feed_item_id=%s: %s",
                        feed_item_id,
                        exc,
                    )
                finally:
                    images_ms += (time.perf_counter() - t_i) * 1000
        else:
            try:
                image_candidates = _extract_image_candidates(source_type, payload)
            except Exception as exc:
                media_ok = False
                logger.warning(
                    "Ошибка извлечения ссылок медиа для feed_item_id=%s (%s): %s",
                    feed_item_id,
                    source_type.value,
                    exc,
                )

        # 2. Сохранение изображений в отдельном потоке (ingest_item_images делает sync HTTP и IO).
        if image_candidates:
            t_i = time.perf_counter()
            try:
                images_saved = await asyncio.to_thread(
                    _persist_item_images_sync, factory, feed_item_id, image_candidates
                )
            except Exception as exc:
                media_ok = False
                logger.warning(
                    "Ошибка сохранения медиа для feed_item_id=%s (%s): %s",
                    feed_item_id,
                    source_type.value,
                    exc,
                )
            finally:
                images_ms += (time.perf_counter() - t_i) * 1000

        # 3. Ограниченный сбор комментариев (sync-клиенты вынесены в asyncio.to_thread).
        t_c = time.perf_counter()
        try:
            if source_type is SourceType.YOUTUBE:
                if yt_api_key:
                    raw_comments = await asyncio.to_thread(
                        fetch_youtube_comments, ext_id, api_key=yt_api_key
                    )
            elif source_type is SourceType.HABR:
                raw_comments = await HabrClient().get_article_comments(ext_id)
            elif source_type is SourceType.REDDIT:
                raw_comments = await asyncio.to_thread(_fetch_reddit_comments_sync, ext_id)
            elif source_type is SourceType.TELEGRAM:
                if tg_ready and tg_connector is not None and tg_channel is not None:
                    raw_comments = await tg_connector.fetch_post_comments(
                        tg_channel,  # type: ignore[arg-type]
                        tg_msg_ids[-1],
                    )
        except Exception as exc:
            comments_ok = False
            logger.warning(
                "Ошибка сбора комментариев для feed_item_id=%s (%s): %s",
                feed_item_id,
                source_type.value,
                exc,
            )
        finally:
            comments_ms += (time.perf_counter() - t_c) * 1000

    # 4. Сохранение комментариев и отметки last_comments_synced_at (без изменения status).
    if comments_ok:
        try:
            with factory() as session:
                if raw_comments:
                    comments_saved = upsert_item_comments(
                        session, feed_item_id=feed_item_id, raw_comments=raw_comments
                    )
                item_row = session.get(FeedItem, feed_item_id)
                if item_row is not None:
                    item_row.last_comments_synced_at = datetime.now(UTC)
                session.commit()
        except Exception as exc:
            comments_ok = False
            logger.warning(
                "Ошибка сохранения комментариев для feed_item_id=%s: %s",
                feed_item_id,
                exc,
            )

    logger.info(
        "Фоновое обогащение медиа/комментариев завершено: source_id=%s type=%s "
        "feed_item_id=%s images_ms=%.1f comments_ms=%.1f images_saved=%s comments_saved=%s "
        "media_ok=%s comments_ok=%s",
        source_id,
        source_type.value,
        feed_item_id,
        images_ms,
        comments_ms,
        images_saved,
        comments_saved,
        media_ok,
        comments_ok,
    )
    return FeedItemEnrichmentResult(
        feed_item_id=feed_item_id,
        images_saved=images_saved,
        comments_saved=comments_saved,
        media_ok=media_ok,
        comments_ok=comments_ok,
    )
