"""Клиенты Redis (sync/async), Pub/Sub-каналы событий и TTL-статусы фонового обогащения."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Literal

import redis
import redis.asyncio as aioredis

from app.core.config import get_settings

logger = logging.getLogger(__name__)

REDIS_SOCKET_TIMEOUT_SECONDS = 1.0

ContentUnitKind = Literal["feed_item", "cluster"]
EnrichmentMediaState = Literal["idle", "pending", "completed", "failed"]
EnrichmentOpinionState = Literal["idle", "pending", "completed", "not_applicable", "failed"]

_MEDIA_STATES = frozenset({"idle", "pending", "completed", "failed"})
_OPINION_STATES = frozenset({"idle", "pending", "completed", "not_applicable", "failed"})

_lock = threading.Lock()
_cached_url: str | None = None
_client: redis.Redis | None = None
_override: Any | None = None
_async_override: Any | None = None
_async_clients: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, tuple[str, aioredis.Redis]
] = weakref.WeakKeyDictionary()


def get_redis_client() -> Any:
    """Возвращает переопределённый тестовый клиент либо ленивый singleton Redis."""
    global _cached_url, _client
    with _lock:
        if _override is not None:
            return _override
        url = get_settings().redis_url.get_secret_value()
        if _client is None or _cached_url != url:
            _client = redis.Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
                socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
            )
            _cached_url = url
        return _client


def set_redis_client_override(client: Any | None) -> None:
    """Подменяет Redis-клиент в тестах (или сбрасывает подмену при передаче None)."""
    global _override
    with _lock:
        _override = client


def get_async_redis_client() -> Any:
    """Возвращает переопределённый тестовый или ленивый async-клиент Redis на текущий loop."""
    with _lock:
        if _async_override is not None:
            return _async_override
    url = get_settings().redis_url.get_secret_value()
    loop = asyncio.get_running_loop()
    cached = _async_clients.get(loop)
    if cached is not None and cached[0] == url:
        return cached[1]
    client = aioredis.Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
        socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
    )
    _async_clients[loop] = (url, client)
    return client


def create_async_pubsub_client() -> tuple[Any, bool]:
    """Создаёт отдельный async-клиент Redis для Pub/Sub без короткого socket_timeout.

    Возвращает пару (клиент, нужно_ли_закрывать_клиент_при_отключении).
    """
    with _lock:
        if _async_override is not None:
            return _async_override, False
    url = get_settings().redis_url.get_secret_value()
    client = aioredis.Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
        socket_timeout=None,
    )
    return client, True


def set_async_redis_client_override(client: Any | None) -> None:
    """Подменяет async Redis-клиент в тестах (или сбрасывает подмену при передаче None)."""
    global _async_override
    with _lock:
        _async_override = client


def user_events_channel(user_id: int) -> str:
    """Возвращает имя Pub/Sub-канала событий персонального запуска пользователя."""
    return f"upivo:events:user:{user_id}"


def item_events_channel(kind: ContentUnitKind, unit_id: int) -> str:
    """Возвращает имя Pub/Sub-канала событий фонового обогащения публикации или кластера."""
    return f"upivo:events:item:{kind}:{unit_id}"


def enrichment_status_key(kind: ContentUnitKind, unit_id: int) -> str:
    """Возвращает Redis-ключ TTL-статуса фонового обогащения."""
    return f"upivo:enrichment:{kind}:{unit_id}"


def default_enrichment_status() -> dict[str, str]:
    """Возвращает безопасный статус обогащения по умолчанию при отсутствии ключа или сбое Redis."""
    return {"media": "idle", "opinion": "idle"}


def _normalize_enrichment_payload(raw: str | bytes | None) -> dict[str, str]:
    if not raw:
        return default_enrichment_status()
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return default_enrichment_status()
    if not isinstance(parsed, dict):
        return default_enrichment_status()
    media = parsed.get("media")
    opinion = parsed.get("opinion")
    result = {
        "media": media if isinstance(media, str) and media in _MEDIA_STATES else "idle",
        "opinion": opinion if isinstance(opinion, str) and opinion in _OPINION_STATES else "idle",
    }
    updated_at = parsed.get("updated_at")
    if isinstance(updated_at, str) and updated_at:
        result["updated_at"] = updated_at
    return result


def _merge_enrichment_status(
    current: dict[str, str],
    *,
    media: EnrichmentMediaState | None,
    opinion: EnrichmentOpinionState | None,
) -> dict[str, str]:
    return {
        "media": media if media is not None else current.get("media", "idle"),
        "opinion": opinion if opinion is not None else current.get("opinion", "idle"),
        "updated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


def _resolve_enrichment_ttl(ttl_seconds: int | None) -> int:
    if ttl_seconds is not None:
        return ttl_seconds
    return get_settings().enrichment_status_ttl_seconds


def _encode_event(event: str, data: dict[str, Any]) -> str:
    return json.dumps({"event": event, "data": data}, ensure_ascii=False, separators=(",", ":"))


def publish_event_sync(channel: str, event: str, data: dict[str, Any]) -> bool:
    """Публикует JSON-событие в Redis Pub/Sub (sync); при сбое возвращает False."""
    try:
        get_redis_client().publish(channel, _encode_event(event, data))
        return True
    except Exception:
        logger.warning(
            "Не удалось опубликовать событие %s в канал Redis %s",
            event,
            channel,
            exc_info=True,
        )
        return False


async def publish_event_async(channel: str, event: str, data: dict[str, Any]) -> bool:
    """Публикует JSON-событие в Redis Pub/Sub (async); при сбое возвращает False."""
    try:
        await get_async_redis_client().publish(channel, _encode_event(event, data))
        return True
    except Exception:
        logger.warning(
            "Не удалось опубликовать событие %s в канал Redis %s",
            event,
            channel,
            exc_info=True,
        )
        return False


@asynccontextmanager
async def subscribe_channels(*channels: str) -> AsyncIterator[Any]:
    """Подписывается на один или несколько каналов Redis Pub/Sub с гарантированной очисткой."""
    if not channels:
        raise ValueError("Требуется указать хотя бы один канал Redis Pub/Sub")
    client, should_close_client = create_async_pubsub_client()
    pubsub = client.pubsub()
    try:
        await pubsub.subscribe(*channels)
        yield pubsub
    finally:
        try:
            await pubsub.unsubscribe(*channels)
        except Exception:
            logger.debug("Ошибка при отписке от каналов Redis %s", channels, exc_info=True)
        try:
            await pubsub.aclose()
        except Exception:
            logger.debug("Ошибка при закрытии Redis Pub/Sub", exc_info=True)
        if should_close_client:
            try:
                await client.aclose()
            except Exception:
                logger.debug("Ошибка при закрытии async Redis-клиента Pub/Sub", exc_info=True)


def get_enrichment_status(kind: ContentUnitKind, unit_id: int) -> dict[str, str]:
    """Читает статус фонового обогащения из Redis; при отсутствии ключа или сбое возвращает idle."""
    key = enrichment_status_key(kind, unit_id)
    try:
        raw = get_redis_client().get(key)
    except Exception:
        logger.warning("Не удалось прочитать статус обогащения Redis для %s", key, exc_info=True)
        return default_enrichment_status()
    return _normalize_enrichment_payload(raw)


async def get_enrichment_status_async(kind: ContentUnitKind, unit_id: int) -> dict[str, str]:
    """Асинхронно читает статус фонового обогащения из Redis с безопасным fallback на idle."""
    key = enrichment_status_key(kind, unit_id)
    try:
        raw = await get_async_redis_client().get(key)
    except Exception:
        logger.warning("Не удалось прочитать статус обогащения Redis для %s", key, exc_info=True)
        return default_enrichment_status()
    return _normalize_enrichment_payload(raw)


def set_enrichment_status(
    kind: ContentUnitKind,
    unit_id: int,
    *,
    media: EnrichmentMediaState | None = None,
    opinion: EnrichmentOpinionState | None = None,
    ttl_seconds: int | None = None,
) -> dict[str, str]:
    """Обновляет TTL-статус фонового обогащения в Redis (sync), сохраняя непереданные поля."""
    key = enrichment_status_key(kind, unit_id)
    ttl = _resolve_enrichment_ttl(ttl_seconds)
    try:
        client = get_redis_client()
        current = _normalize_enrichment_payload(client.get(key))
        updated = _merge_enrichment_status(current, media=media, opinion=opinion)
        client.set(key, json.dumps(updated, ensure_ascii=False, separators=(",", ":")), ex=ttl)
        return updated
    except Exception:
        logger.warning("Не удалось обновить статус обогащения Redis для %s", key, exc_info=True)
        return _merge_enrichment_status(default_enrichment_status(), media=media, opinion=opinion)


async def set_enrichment_status_async(
    kind: ContentUnitKind,
    unit_id: int,
    *,
    media: EnrichmentMediaState | None = None,
    opinion: EnrichmentOpinionState | None = None,
    ttl_seconds: int | None = None,
) -> dict[str, str]:
    """Асинхронно обновляет TTL-статус фонового обогащения в Redis, сохраняя непереданные поля."""
    key = enrichment_status_key(kind, unit_id)
    ttl = _resolve_enrichment_ttl(ttl_seconds)
    try:
        client = get_async_redis_client()
        current = _normalize_enrichment_payload(await client.get(key))
        updated = _merge_enrichment_status(current, media=media, opinion=opinion)
        payload = json.dumps(updated, ensure_ascii=False, separators=(",", ":"))
        await client.set(key, payload, ex=ttl)
        return updated
    except Exception:
        logger.warning("Не удалось обновить статус обогащения Redis для %s", key, exc_info=True)
        return _merge_enrichment_status(default_enrichment_status(), media=media, opinion=opinion)
