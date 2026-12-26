"""Общий протокол SourceDiscoveryProvider, Redis-кэш и rate limit хелперы."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Protocol

from redis.exceptions import RedisError

from app.core.config import Settings, get_settings
from app.core.rate_limit import check_rate_limit
from app.core.redis import get_redis_client
from app.models.enums import SourceType
from app.services.source_discovery.catalog import RawCatalogEntry
from app.services.source_verification import RateLimitActor, SourceRateLimitError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DiscoverySearchResult:
    """Результат работы провайдера поиска до подписи candidate_token."""

    items: list[RawCatalogEntry]
    degraded: bool = False
    message: str | None = None


class SourceDiscoveryProvider(Protocol):
    """Провайдер-независимый контракт обнаружения источников."""

    platform: SourceType

    async def search(
        self,
        query: str,
        *,
        limit: int = 15,
        actor: RateLimitActor | None = None,
    ) -> DiscoverySearchResult:
        """Выполняет поиск источников по запросу."""
        ...


def normalize_discovery_query(query: str) -> str:
    """Нормализует поисковый запрос для стабильных ключей Redis-кэша."""
    return " ".join(query.strip().lower().split())


def build_search_cache_key(platform: SourceType, query: str, limit: int) -> str:
    norm = normalize_discovery_query(query)
    digest = hashlib.sha256(f"{platform.value}:{limit}:{norm}".encode()).hexdigest()[:24]
    return f"discovery:search:v1:{platform.value}:{digest}"


def build_folder_cache_key(slug: str) -> str:
    digest = hashlib.sha256(slug.strip().lower().encode()).hexdigest()[:24]
    return f"discovery:tg_folder:v1:{digest}"


def cache_get_json(key: str) -> dict | list | None:
    """Безопасно читает JSON из Redis (graceful miss при недоступности Redis)."""
    try:
        raw = get_redis_client().get(key)
        if not raw:
            return None
        data = json.loads(raw)
        if isinstance(data, (dict, list)):
            return data
        return None
    except (RedisError, OSError, ValueError, TypeError):
        logger.debug("Redis cache miss/error for key=%s", key)
        return None


def cache_set_json(key: str, value: dict | list, *, ttl_seconds: int) -> None:
    """Безопасно записывает JSON в Redis с TTL."""
    if ttl_seconds <= 0:
        return
    try:
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        get_redis_client().setex(key, int(ttl_seconds), payload)
    except (RedisError, OSError, ValueError, TypeError):
        logger.debug("Redis cache write error for key=%s", key)


def serialize_entries(entries: list[RawCatalogEntry]) -> list[dict]:
    """Сериализует RawCatalogEntry в JSON-совместимый список словарей."""
    return [
        {
            "platform": e.platform.value,
            "external_id": e.external_id,
            "canonical_url": e.canonical_url,
            "title": e.title,
            "subtitle": e.subtitle,
            "category": e.category,
            "subscribers_count": e.subscribers_count,
            "avatar_url": e.avatar_url,
        }
        for e in entries
    ]


def deserialize_entries(raw: object) -> list[RawCatalogEntry]:
    """Восстанавливает RawCatalogEntry из закэшированного JSON."""
    if not isinstance(raw, list):
        return []
    result: list[RawCatalogEntry] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            avatar = item.get("avatar_url")
            if avatar is not None and not str(avatar).startswith("https://"):
                avatar = None
            result.append(
                RawCatalogEntry(
                    platform=SourceType(str(item["platform"])),
                    external_id=str(item["external_id"]),
                    canonical_url=str(item["canonical_url"]),
                    title=str(item["title"]),
                    subtitle=str(item["subtitle"]) if item.get("subtitle") is not None else None,
                    category=str(item["category"]) if item.get("category") is not None else None,
                    subscribers_count=(
                        int(item["subscribers_count"])
                        if item.get("subscribers_count") is not None
                        else None
                    ),
                    avatar_url=str(avatar) if avatar is not None else None,
                )
            )
        except (KeyError, ValueError, TypeError):
            continue
    return result


def enforce_catalog_rate_limit(
    *,
    user_id: int | None,
    client_ip: str,
    settings: Settings | None = None,
) -> None:
    """Проверяет rate limit для публичного каталога (60/min auth, 30/min guest IP)."""
    _ = settings
    if user_id is not None:
        result = check_rate_limit(
            f"rl:discovery:catalog:user:{user_id}",
            limit=60,
            window_seconds=60,
        )
    else:
        safe_ip = (client_ip or "unknown").strip()[:64]
        result = check_rate_limit(
            f"rl:discovery:catalog:ip:{safe_ip}",
            limit=30,
            window_seconds=60,
        )
    if not result.allowed:
        raise SourceRateLimitError(retry_after_seconds=result.retry_after_seconds)


async def enforce_search_rate_limit(
    *,
    user_id: int | None,
    client_ip: str,
    settings: Settings | None = None,
) -> None:
    """Проверяет rate limit для публичного поиска (20/min auth, 10/min guest IP)."""
    conf = settings or get_settings()
    if user_id is not None:
        result = await asyncio.to_thread(
            check_rate_limit,
            f"rl:discovery:search:user:{user_id}",
            limit=conf.source_discovery_search_user_rate_limit_per_min,
            window_seconds=60,
        )
    else:
        safe_ip = (client_ip or "unknown").strip()[:64]
        result = await asyncio.to_thread(
            check_rate_limit,
            f"rl:discovery:search:ip:{safe_ip}",
            limit=conf.source_discovery_search_guest_ip_rate_limit_per_min,
            window_seconds=60,
        )
    if not result.allowed:
        raise SourceRateLimitError(retry_after_seconds=result.retry_after_seconds)


async def enforce_folder_rate_limit(
    *,
    user_id: int,
    settings: Settings | None = None,
) -> None:
    """Проверяет rate limit для импорта папок Telegram (5/min на пользователя)."""
    conf = settings or get_settings()
    result = await asyncio.to_thread(
        check_rate_limit,
        f"rl:discovery:tg_folder:user:{user_id}",
        limit=conf.source_discovery_folder_user_rate_limit_per_min,
        window_seconds=60,
    )
    if not result.allowed:
        raise SourceRateLimitError(retry_after_seconds=result.retry_after_seconds)
