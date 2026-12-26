"""HTTP-провайдеры поиска источников: Habr, Reddit, YouTube (под safe_fetch_bounded)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from urllib.parse import quote_plus, urlencode

import httpx

from app.core.config import Settings, get_settings
from app.core.safe_http import SafeHTTPError, safe_fetch_bounded
from app.models.enums import SourceType
from app.services.source_discovery.base import (
    DiscoverySearchResult,
    build_search_cache_key,
    cache_get_json,
    cache_set_json,
    deserialize_entries,
    normalize_discovery_query,
    serialize_entries,
)
from app.services.source_discovery.catalog import RawCatalogEntry, filter_catalog_entries
from app.services.source_parsing import SourceParsingError, parse_source_input
from app.services.source_verification import (
    RateLimitActor,
    SourceRateLimitError,
    SourceVerificationNotFoundError,
    SourceVerificationUnavailableError,
    verify_and_resolve_source,
)

logger = logging.getLogger(__name__)

HABR_ALLOWED_HOSTS = frozenset({"habr.com"})
REDDIT_ALLOWED_HOSTS = frozenset({"www.reddit.com"})
YOUTUBE_API_ALLOWED_HOSTS = frozenset({"www.googleapis.com"})

_USER_AGENT = "UpivoSourceDiscovery/1.0 (+https://upivo.app)"
_EMPTY_SEARCH_CACHE_TTL_SECONDS = 120
_SUBREDDIT_NAME_RE = re.compile(r"^[A-Za-z0-9_]{2,21}$")
_HABR_SLUG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
_YOUTUBE_HANDLE_RE = re.compile(r"^@[A-Za-z0-9._-]{3,50}$")


def _search_cache_ttl(conf: Settings, items: list[RawCatalogEntry]) -> int:
    ttl = conf.source_discovery_cache_ttl_seconds
    if not items:
        return min(_EMPTY_SEARCH_CACHE_TTL_SECONDS, ttl)
    return ttl


def _clean_https_url(raw: object) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    url = raw.strip()
    if url.startswith("https://"):
        return url[:1024]
    return None


def _dedupe_entries(entries: list[RawCatalogEntry], limit: int) -> list[RawCatalogEntry]:
    result: list[RawCatalogEntry] = []
    seen: set[tuple[SourceType, str]] = set()
    for entry in entries:
        key = (entry.platform, entry.external_id.lower())
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
        if len(result) >= limit:
            break
    return result


class HabrDiscoveryProvider:
    """Поиск хабов и блогов компаний Habr через каталог + habr.com/kek/v2/."""

    platform = SourceType.HABR

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    async def search(
        self,
        query: str,
        *,
        limit: int = 15,
        actor: RateLimitActor | None = None,
    ) -> DiscoverySearchResult:
        _ = actor
        conf = self._settings or get_settings()
        norm = normalize_discovery_query(query)
        catalog_hits = filter_catalog_entries(self.platform, norm, limit=limit)
        if not norm:
            return DiscoverySearchResult(items=catalog_hits)

        cache_key = build_search_cache_key(self.platform, norm, limit)
        cached = await asyncio.to_thread(cache_get_json, cache_key)
        if isinstance(cached, dict):
            return DiscoverySearchResult(
                items=deserialize_entries(cached.get("items"))[:limit],
                degraded=bool(cached.get("degraded", False)),
                message=cached.get("message"),
            )

        live_hits: list[RawCatalogEntry] = []
        degraded = False
        try:
            live_hits, degraded = await asyncio.to_thread(self._fetch_habr_sync, norm, limit)
        except (SafeHTTPError, ValueError, TypeError) as exc:
            logger.warning("Habr discovery search failed: %s", exc)
            degraded = True

        merged = _dedupe_entries([*catalog_hits, *live_hits], limit=limit)
        if not degraded:
            await asyncio.to_thread(
                cache_set_json,
                cache_key,
                {"items": serialize_entries(merged), "degraded": False, "message": None},
                ttl_seconds=_search_cache_ttl(conf, merged),
            )
        return DiscoverySearchResult(items=merged, degraded=degraded)

    def _fetch_habr_sync(self, query: str, limit: int) -> tuple[list[RawCatalogEntry], bool]:
        items: list[RawCatalogEntry] = []
        degraded = False
        encoded = quote_plus(query)
        endpoints = (
            (f"https://habr.com/kek/v2/hubs/search?q={encoded}&page=1", "hubs", "Хаб · Habr"),
            (
                f"https://habr.com/kek/v2/companies/search?q={encoded}&page=1",
                "companies",
                "Компания · Habr",
            ),
        )
        for url, kind, subtitle in endpoints:
            if len(items) >= limit:
                break
            res = safe_fetch_bounded(
                url,
                allowed_hosts=HABR_ALLOWED_HOSTS,
                headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
                timeout_seconds=6.0,
                max_bytes=512 * 1024,
                transport=self._transport,
                read_body_only_on_200=True,
            )
            if res.status_code != 200:
                logger.warning("Habr discovery returned HTTP %s for %s", res.status_code, kind)
                degraded = True
                continue
            if not res.body:
                continue
            payload = json.loads(res.body.decode("utf-8", errors="replace"))
            refs_key = "hubRefs" if kind == "hubs" else "companyRefs"
            ids_key = "hubIds" if kind == "hubs" else "companyIds"
            refs = payload.get(refs_key) if isinstance(payload, dict) else None
            ids = payload.get(ids_key) if isinstance(payload, dict) else None
            if not isinstance(refs, dict):
                continue
            ordered_keys = ids if isinstance(ids, list) else list(refs.keys())
            for raw_key in ordered_keys:
                if len(items) >= limit:
                    break
                obj = refs.get(str(raw_key))
                if not isinstance(obj, dict):
                    continue
                alias = str(obj.get("alias") or raw_key).strip().lower()
                if not _HABR_SLUG_RE.match(alias):
                    continue
                title = str(obj.get("titleHtml") or obj.get("title") or alias).strip()
                title = re.sub(r"<[^>]+>", "", title).strip()[:255] or alias
                canonical_url = f"https://habr.com/ru/rss/{kind}/{alias}/articles/"
                try:
                    parsed = parse_source_input(canonical_url, expected_platform=SourceType.HABR)
                except SourceParsingError:
                    continue
                stats = obj.get("statistics")
                subscribers = None
                if isinstance(stats, dict) and stats.get("subscribersCount") is not None:
                    try:
                        subscribers = max(0, int(stats["subscribersCount"]))
                    except (ValueError, TypeError):
                        subscribers = None
                avatar = _clean_https_url(obj.get("imageUrl"))
                items.append(
                    RawCatalogEntry(
                        platform=SourceType.HABR,
                        external_id=parsed.external_id,
                        canonical_url=parsed.canonical_url,
                        title=title,
                        subtitle=subtitle,
                        category=None,
                        subscribers_count=subscribers,
                        avatar_url=avatar,
                    )
                )
        return items, degraded


class RedditDiscoveryProvider:
    """Поиск публичных сабреддитов через каталог + reddit.com/subreddits/search.json."""

    platform = SourceType.REDDIT

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    async def search(
        self,
        query: str,
        *,
        limit: int = 15,
        actor: RateLimitActor | None = None,
    ) -> DiscoverySearchResult:
        _ = actor
        conf = self._settings or get_settings()
        norm = normalize_discovery_query(query).removeprefix("r/")
        catalog_hits = filter_catalog_entries(self.platform, norm, limit=limit)
        if not norm:
            return DiscoverySearchResult(items=catalog_hits)

        cache_key = build_search_cache_key(self.platform, norm, limit)
        cached = await asyncio.to_thread(cache_get_json, cache_key)
        if isinstance(cached, dict):
            return DiscoverySearchResult(
                items=deserialize_entries(cached.get("items"))[:limit],
                degraded=bool(cached.get("degraded", False)),
                message=cached.get("message"),
            )

        live_hits: list[RawCatalogEntry] = []
        degraded = False
        try:
            live_hits, degraded = await asyncio.to_thread(self._fetch_reddit_sync, norm, limit)
        except (SafeHTTPError, ValueError, TypeError) as exc:
            logger.warning("Reddit discovery search failed: %s", exc)
            degraded = True

        merged = _dedupe_entries([*catalog_hits, *live_hits], limit=limit)
        if not degraded:
            await asyncio.to_thread(
                cache_set_json,
                cache_key,
                {"items": serialize_entries(merged), "degraded": False, "message": None},
                ttl_seconds=_search_cache_ttl(conf, merged),
            )
        return DiscoverySearchResult(items=merged, degraded=degraded)

    def _fetch_reddit_sync(self, query: str, limit: int) -> tuple[list[RawCatalogEntry], bool]:
        params = urlencode(
            {
                "q": query,
                "limit": min(max(limit, 1), 25),
                "include_over_18": "off",
                "sort": "relevance",
            }
        )
        url = f"https://www.reddit.com/subreddits/search.json?{params}"
        res = safe_fetch_bounded(
            url,
            allowed_hosts=REDDIT_ALLOWED_HOSTS,
            headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
            timeout_seconds=6.0,
            max_bytes=512 * 1024,
            transport=self._transport,
            read_body_only_on_200=True,
        )
        if res.status_code != 200:
            logger.warning("Reddit discovery returned HTTP %s", res.status_code)
            return [], True
        if not res.body:
            return [], False
        payload = json.loads(res.body.decode("utf-8", errors="replace"))
        children = payload.get("data", {}).get("children", []) if isinstance(payload, dict) else []
        if not isinstance(children, list):
            return [], False
        items: list[RawCatalogEntry] = []
        for child in children:
            if len(items) >= limit:
                break
            data = child.get("data") if isinstance(child, dict) else None
            if not isinstance(data, dict):
                continue
            if data.get("over18") is True:
                continue
            display_name = str(data.get("display_name") or "").strip()
            if not _SUBREDDIT_NAME_RE.match(display_name):
                continue
            slug = display_name.lower()
            title = f"r/{display_name}"
            public_desc = str(data.get("public_description") or "").strip()
            subtitle = f"Reddit · {public_desc[:60]}" if public_desc else "Reddit"
            subscribers = None
            if data.get("subscribers") is not None:
                try:
                    subscribers = max(0, int(data["subscribers"]))
                except (ValueError, TypeError):
                    subscribers = None
            avatar = _clean_https_url(data.get("community_icon") or data.get("icon_img"))
            items.append(
                RawCatalogEntry(
                    platform=SourceType.REDDIT,
                    external_id=slug,
                    canonical_url=f"https://www.reddit.com/r/{slug}/",
                    title=title,
                    subtitle=subtitle[:255],
                    category=None,
                    subscribers_count=subscribers,
                    avatar_url=avatar,
                )
            )
        return items, False


class YouTubeDiscoveryProvider:
    """Поиск YouTube-каналов через каталог + YouTube Data API (или @handle резолвер)."""

    platform = SourceType.YOUTUBE

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    async def search(
        self,
        query: str,
        *,
        limit: int = 15,
        actor: RateLimitActor | None = None,
    ) -> DiscoverySearchResult:
        conf = self._settings or get_settings()
        raw_query = query.strip()
        norm = normalize_discovery_query(raw_query)
        catalog_hits = filter_catalog_entries(self.platform, norm, limit=limit)
        if not norm:
            return DiscoverySearchResult(items=catalog_hits)

        cache_key = build_search_cache_key(self.platform, norm, limit)
        cached = await asyncio.to_thread(cache_get_json, cache_key)
        if isinstance(cached, dict):
            return DiscoverySearchResult(
                items=deserialize_entries(cached.get("items"))[:limit],
                degraded=bool(cached.get("degraded", False)),
                message=cached.get("message"),
            )

        live_hits: list[RawCatalogEntry] = []
        degraded = False
        message: str | None = None
        api_key = conf.youtube_api_key.get_secret_value().strip()
        if api_key:
            try:
                live_hits, degraded = await asyncio.to_thread(
                    self._fetch_youtube_api_sync, raw_query, limit, api_key
                )
            except (SafeHTTPError, ValueError, TypeError) as exc:
                logger.warning("YouTube Data API discovery failed: %s", exc)
                degraded = True
        elif _YOUTUBE_HANDLE_RE.match(raw_query) and actor is not None:
            try:
                resolved = await asyncio.to_thread(
                    self._resolve_handle_sync,
                    raw_query,
                    actor=actor,
                )
                if resolved is not None:
                    live_hits = [resolved]
            except SourceRateLimitError as exc:
                logger.info("YouTube handle lookup rate limited: %s", exc)
                degraded = True
                message = "Слишком много проверок YouTube-каналов. Попробуйте снова через минуту."
            except (
                SourceVerificationNotFoundError,
                SourceVerificationUnavailableError,
                ValueError,
            ) as exc:
                logger.debug("YouTube handle resolve miss for %s: %s", raw_query, exc)

        merged = _dedupe_entries([*catalog_hits, *live_hits], limit=limit)
        if not degraded and (live_hits or api_key):
            await asyncio.to_thread(
                cache_set_json,
                cache_key,
                {"items": serialize_entries(merged), "degraded": False, "message": None},
                ttl_seconds=_search_cache_ttl(conf, merged),
            )
        return DiscoverySearchResult(items=merged, degraded=degraded, message=message)

    def _fetch_youtube_api_sync(
        self,
        query: str,
        limit: int,
        api_key: str,
    ) -> tuple[list[RawCatalogEntry], bool]:
        params = urlencode(
            {
                "part": "snippet",
                "type": "channel",
                "q": query,
                "maxResults": min(max(limit, 1), 25),
                "key": api_key,
            }
        )
        url = f"https://www.googleapis.com/youtube/v3/search?{params}"
        res = safe_fetch_bounded(
            url,
            allowed_hosts=YOUTUBE_API_ALLOWED_HOSTS,
            headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
            timeout_seconds=6.0,
            max_bytes=512 * 1024,
            transport=self._transport,
            read_body_only_on_200=True,
        )
        if res.status_code != 200:
            logger.warning("YouTube Data API discovery returned HTTP %s", res.status_code)
            return [], True
        if not res.body:
            return [], False
        payload = json.loads(res.body.decode("utf-8", errors="replace"))
        raw_items = payload.get("items", []) if isinstance(payload, dict) else []
        if not isinstance(raw_items, list):
            return [], False
        items: list[RawCatalogEntry] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            id_obj = entry.get("id")
            snippet = entry.get("snippet")
            if not isinstance(id_obj, dict) or not isinstance(snippet, dict):
                continue
            channel_id = str(id_obj.get("channelId") or "").strip()
            if not channel_id.startswith("UC") or len(channel_id) != 24:
                continue
            title = str(snippet.get("channelTitle") or snippet.get("title") or channel_id).strip()
            desc = str(snippet.get("description") or "").strip()
            raw_thumbs = snippet.get("thumbnails")
            thumbs = raw_thumbs if isinstance(raw_thumbs, dict) else {}
            default_thumb = thumbs.get("default") if isinstance(thumbs, dict) else None
            avatar = (
                _clean_https_url(default_thumb.get("url"))
                if isinstance(default_thumb, dict)
                else None
            )
            items.append(
                RawCatalogEntry(
                    platform=SourceType.YOUTUBE,
                    external_id=channel_id,
                    canonical_url=f"https://www.youtube.com/channel/{channel_id}",
                    title=title[:255],
                    subtitle=(desc[:60] if desc else "YouTube"),
                    category=None,
                    subscribers_count=None,
                    avatar_url=avatar,
                )
            )
        return items, False

    def _resolve_handle_sync(
        self,
        handle: str,
        *,
        actor: RateLimitActor,
    ) -> RawCatalogEntry | None:
        parsed = parse_source_input(
            f"https://www.youtube.com/{handle}",
            expected_platform=SourceType.YOUTUBE,
        )
        resolved = verify_and_resolve_source(parsed, actor=actor)
        if not resolved.external_id.startswith("UC"):
            return None
        return RawCatalogEntry(
            platform=SourceType.YOUTUBE,
            external_id=resolved.external_id,
            canonical_url=resolved.canonical_url,
            title=resolved.name[:255],
            subtitle=handle,
            category=None,
            subscribers_count=None,
        )
