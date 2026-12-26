"""Telegram-провайдер поиска каналов и импорта папок t.me/addlist/<slug>."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.core.config import Settings, get_settings
from app.core.rate_limit import check_rate_limit
from app.models.enums import SourceType
from app.services.source_discovery.base import (
    DiscoverySearchResult,
    build_folder_cache_key,
    build_search_cache_key,
    cache_get_json,
    cache_set_json,
    deserialize_entries,
    normalize_discovery_query,
    serialize_entries,
)
from app.services.source_discovery.catalog import RawCatalogEntry, filter_catalog_entries

logger = logging.getLogger(__name__)

TELEGRAM_ADDLIST_HOSTS = frozenset({"t.me", "telegram.me"})
_ADDLIST_PATH_RE = re.compile(r"^/addlist/([A-Za-z0-9_-]{3,64})/?$")
_CHANNEL_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")

TG_FLOOD_WAIT_CACHE_KEY = "discovery:tg:flood_wait"
TG_DISCOVERY_TIMEOUT_SECONDS = 10.0
TG_DISCOVERY_DISCONNECT_TIMEOUT_SECONDS = 5.0
TG_LIVE_SEARCH_GLOBAL_RATE_LIMIT_PER_MIN = 15
TG_LIVE_SEARCH_RATE_LIMIT_KEY = "rl:discovery:tg:live_search:global"

MSG_INVALID_FOLDER_URL = (
    "Укажите корректную ссылку на папку Telegram вида https://t.me/addlist/..."
)
MSG_TELEGRAM_DISCOVERY_UNAVAILABLE = (
    "Импорт папок Telegram временно недоступен: сервис поиска Telegram не настроен."
)
MSG_TELEGRAM_FLOOD_WAIT = "Поиск Telegram временно перегружен, попробуйте через минуту"
MSG_TELEGRAM_FOLDER_NOT_FOUND = (
    "Папка Telegram не найдена или ссылка устарела. Проверьте ссылку и попробуйте снова."
)
MSG_TELEGRAM_CATALOG_FALLBACK = (
    "Живой поиск Telegram недоступен — показаны каналы из каталога."
)

# Общий async lock для сериализации запросов к выделенной discovery-сессии.
_DISCOVERY_LOCK = asyncio.Lock()


class InvalidTelegramFolderUrlError(ValueError):
    """Некорректный формат ссылки на папку Telegram."""


class TelegramDiscoveryUnavailableError(RuntimeError):
    """Выделенная Telegram discovery-сессия не настроена или временно недоступна."""


class TelegramDiscoveryFloodWaitError(RuntimeError):
    """Превышен лимит запросов Telegram (FloodWait)."""

    def __init__(
        self,
        message: str = MSG_TELEGRAM_FLOOD_WAIT,
        *,
        retry_after_seconds: int = 60,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = max(1, int(retry_after_seconds))


class TelegramFolderNotFoundError(LookupError):
    """Папка Telegram по указанному slug не найдена или недействительна."""


@dataclass(frozen=True, slots=True)
class TelegramFolderImportResult:
    """Результат импорта папки Telegram до подписи candidate_token."""

    folder_title: str
    items: list[RawCatalogEntry]
    skipped_non_channel_count: int


def parse_telegram_folder_slug(raw_url: str) -> str:
    """Строго валидирует ссылку t.me/addlist/<slug> / telegram.me/addlist/<slug>."""
    text = (raw_url or "").strip()
    if not text or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text) or "\\" in text:
        raise InvalidTelegramFolderUrlError(MSG_INVALID_FOLDER_URL)

    candidate = text if "://" in text else f"https://{text}"
    try:
        parsed = urlsplit(candidate)
    except ValueError as exc:
        raise InvalidTelegramFolderUrlError(MSG_INVALID_FOLDER_URL) from exc

    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise InvalidTelegramFolderUrlError(MSG_INVALID_FOLDER_URL)
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise InvalidTelegramFolderUrlError(MSG_INVALID_FOLDER_URL)
    host = (parsed.hostname or "").lower()
    if host not in TELEGRAM_ADDLIST_HOSTS:
        raise InvalidTelegramFolderUrlError(MSG_INVALID_FOLDER_URL)
    if parsed.port is not None and parsed.port not in {80, 443}:
        raise InvalidTelegramFolderUrlError(MSG_INVALID_FOLDER_URL)

    match = _ADDLIST_PATH_RE.match(parsed.path or "")
    if match is None:
        raise InvalidTelegramFolderUrlError(MSG_INVALID_FOLDER_URL)
    return match.group(1)


def is_public_broadcast_channel(entity: Any) -> bool:
    """Возвращает True строго для публичных broadcast-каналов (без групп, ботов и юзеров)."""
    from telethon.tl.types import Channel

    if not isinstance(entity, Channel):
        return False
    if getattr(entity, "broadcast", False) is not True:
        return False
    username = str(getattr(entity, "username", "") or "").strip().lstrip("@")
    if not username or not _CHANNEL_USERNAME_RE.match(username):
        return False
    return True


def _entity_to_entry(entity: Any) -> RawCatalogEntry:
    username = str(entity.username).strip().lstrip("@")
    external_id = username.lower()
    title = str(getattr(entity, "title", None) or f"@{username}").strip()[:255]
    raw_count = getattr(entity, "participants_count", None)
    subscribers = None
    if isinstance(raw_count, int) and raw_count >= 0:
        subscribers = raw_count
    return RawCatalogEntry(
        platform=SourceType.TELEGRAM,
        external_id=external_id,
        canonical_url=f"https://t.me/{external_id}",
        title=title,
        subtitle=f"@{username}",
        category=None,
        subscribers_count=subscribers,
    )


def _is_flood_wait_error(exc: BaseException) -> bool:
    return type(exc).__name__ == "FloodWaitError"


def _flood_wait_seconds(exc: BaseException) -> int:
    value = getattr(exc, "seconds", 60)
    try:
        return max(1, int(value))
    except (ValueError, TypeError):
        return 60


async def _get_flood_wait_retry_after() -> int | None:
    cached = await asyncio.to_thread(cache_get_json, TG_FLOOD_WAIT_CACHE_KEY)
    if isinstance(cached, dict):
        try:
            return max(1, int(cached.get("retry_after_seconds") or 60))
        except (ValueError, TypeError):
            return 60
    return None


async def _set_flood_wait(retry_after_seconds: int) -> None:
    ttl = max(1, int(retry_after_seconds))
    await asyncio.to_thread(
        cache_set_json,
        TG_FLOOD_WAIT_CACHE_KEY,
        {"retry_after_seconds": ttl},
        ttl_seconds=ttl,
    )


def _dedupe_entries(entries: list[RawCatalogEntry], limit: int) -> list[RawCatalogEntry]:
    result: list[RawCatalogEntry] = []
    seen: set[str] = set()
    for entry in entries:
        key = entry.external_id.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
        if len(result) >= limit:
            break
    return result


class TelegramDiscoveryProvider:
    """Поиск публичных каналов и импорт папок через выделенную TELEGRAM_DISCOVERY_SESSION."""

    platform = SourceType.TELEGRAM

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client_factory: Any | None = None,
    ) -> None:
        self._settings = settings
        self._client_factory = client_factory

    def _discovery_credentials(self) -> tuple[int, str, str] | None:
        conf = self._settings or get_settings()
        # СТРОГО только telegram_discovery_session (никогда не settings.telegram_session!).
        session_str = conf.telegram_discovery_session.get_secret_value().strip()
        api_id_raw = conf.telegram_api_id.strip()
        api_hash = conf.telegram_api_hash.get_secret_value().strip()
        if not session_str or not api_id_raw or not api_hash:
            return None
        try:
            api_id = int(api_id_raw)
        except ValueError:
            return None
        if api_id <= 0:
            return None
        return api_id, api_hash, session_str

    def _build_client(self, api_id: int, api_hash: str, session_str: str) -> Any:
        if self._client_factory is not None:
            return self._client_factory(api_id, api_hash, session_str)
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        return TelegramClient(StringSession(session_str), api_id, api_hash)

    async def search(
        self,
        query: str,
        *,
        limit: int = 15,
        actor: Any | None = None,
    ) -> DiscoverySearchResult:
        _ = actor
        conf = self._settings or get_settings()
        norm = normalize_discovery_query(query).lstrip("@")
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

        creds = self._discovery_credentials()
        if creds is None:
            return DiscoverySearchResult(
                items=catalog_hits,
                degraded=True,
                message=MSG_TELEGRAM_CATALOG_FALLBACK,
            )

        if await _get_flood_wait_retry_after() is not None:
            return DiscoverySearchResult(
                items=catalog_hits,
                degraded=True,
                message=MSG_TELEGRAM_FLOOD_WAIT,
            )

        rl = await asyncio.to_thread(
            check_rate_limit,
            TG_LIVE_SEARCH_RATE_LIMIT_KEY,
            limit=TG_LIVE_SEARCH_GLOBAL_RATE_LIMIT_PER_MIN,
            window_seconds=60,
        )
        if not rl.allowed:
            return DiscoverySearchResult(
                items=catalog_hits,
                degraded=True,
                message=MSG_TELEGRAM_FLOOD_WAIT,
            )

        try:
            live_hits = await self._search_telethon(creds, norm, limit=limit)
        except TelegramDiscoveryFloodWaitError:
            return DiscoverySearchResult(
                items=catalog_hits,
                degraded=True,
                message=MSG_TELEGRAM_FLOOD_WAIT,
            )
        except Exception as exc:
            logger.warning("Telegram discovery search failed: %s", type(exc).__name__)
            return DiscoverySearchResult(
                items=catalog_hits,
                degraded=True,
                message=MSG_TELEGRAM_CATALOG_FALLBACK,
            )

        merged = _dedupe_entries([*catalog_hits, *live_hits], limit=limit)
        await asyncio.to_thread(
            cache_set_json,
            cache_key,
            {"items": serialize_entries(merged), "degraded": False, "message": None},
            ttl_seconds=conf.source_discovery_cache_ttl_seconds,
        )
        return DiscoverySearchResult(items=merged, degraded=False)

    async def _search_telethon(
        self,
        creds: tuple[int, str, str],
        query: str,
        *,
        limit: int,
    ) -> list[RawCatalogEntry]:
        from telethon.tl.functions.contacts import SearchRequest

        retry_after = await _get_flood_wait_retry_after()
        if retry_after is not None:
            raise TelegramDiscoveryFloodWaitError(
                MSG_TELEGRAM_FLOOD_WAIT,
                retry_after_seconds=retry_after,
            )

        api_id, api_hash, session_str = creds
        async with _DISCOVERY_LOCK:
            client = self._build_client(api_id, api_hash, session_str)
            try:
                await asyncio.wait_for(
                    client.connect(),
                    timeout=TG_DISCOVERY_TIMEOUT_SECONDS,
                )
                response = await asyncio.wait_for(
                    client(SearchRequest(q=query, limit=min(max(limit, 1), 25))),
                    timeout=TG_DISCOVERY_TIMEOUT_SECONDS,
                )
            except Exception as exc:
                if _is_flood_wait_error(exc):
                    wait_seconds = _flood_wait_seconds(exc)
                    await _set_flood_wait(wait_seconds)
                    raise TelegramDiscoveryFloodWaitError(
                        MSG_TELEGRAM_FLOOD_WAIT,
                        retry_after_seconds=wait_seconds,
                    ) from exc
                raise
            finally:
                try:
                    await asyncio.wait_for(
                        client.disconnect(),
                        timeout=TG_DISCOVERY_DISCONNECT_TIMEOUT_SECONDS,
                    )
                except Exception:
                    pass

        chats = getattr(response, "chats", None) or []
        entries: list[RawCatalogEntry] = []
        for entity in chats:
            if not is_public_broadcast_channel(entity):
                continue
            entries.append(_entity_to_entry(entity))
            if len(entries) >= limit:
                break
        return entries

    async def import_telegram_folder(self, url: str) -> TelegramFolderImportResult:
        """Проверяет папку t.me/addlist/<slug> и возвращает только публичные каналы."""
        conf = self._settings or get_settings()
        slug = parse_telegram_folder_slug(url)

        cache_key = build_folder_cache_key(slug)
        cached = await asyncio.to_thread(cache_get_json, cache_key)
        if isinstance(cached, dict):
            return TelegramFolderImportResult(
                folder_title=str(cached.get("folder_title") or "Папка Telegram"),
                items=deserialize_entries(cached.get("items")),
                skipped_non_channel_count=max(0, int(cached.get("skipped_non_channel_count") or 0)),
            )

        creds = self._discovery_credentials()
        if creds is None:
            raise TelegramDiscoveryUnavailableError(MSG_TELEGRAM_DISCOVERY_UNAVAILABLE)

        result = await self._fetch_folder_telethon(creds, slug)
        await asyncio.to_thread(
            cache_set_json,
            cache_key,
            {
                "folder_title": result.folder_title,
                "items": serialize_entries(result.items),
                "skipped_non_channel_count": result.skipped_non_channel_count,
            },
            ttl_seconds=conf.source_discovery_folder_cache_ttl_seconds,
        )
        return result

    async def _fetch_folder_telethon(
        self,
        creds: tuple[int, str, str],
        slug: str,
    ) -> TelegramFolderImportResult:
        from telethon.tl.functions.chatlists import CheckChatlistInviteRequest

        retry_after = await _get_flood_wait_retry_after()
        if retry_after is not None:
            raise TelegramDiscoveryFloodWaitError(
                MSG_TELEGRAM_FLOOD_WAIT,
                retry_after_seconds=retry_after,
            )

        api_id, api_hash, session_str = creds
        async with _DISCOVERY_LOCK:
            client = self._build_client(api_id, api_hash, session_str)
            try:
                await asyncio.wait_for(
                    client.connect(),
                    timeout=TG_DISCOVERY_TIMEOUT_SECONDS,
                )
                invite = await asyncio.wait_for(
                    client(CheckChatlistInviteRequest(slug=slug)),
                    timeout=TG_DISCOVERY_TIMEOUT_SECONDS,
                )
            except Exception as exc:
                if _is_flood_wait_error(exc):
                    wait_seconds = _flood_wait_seconds(exc)
                    await _set_flood_wait(wait_seconds)
                    raise TelegramDiscoveryFloodWaitError(
                        MSG_TELEGRAM_FLOOD_WAIT,
                        retry_after_seconds=wait_seconds,
                    ) from exc
                exc_name = type(exc).__name__
                not_found_errors = {
                    "InviteSlugExpiredError",
                    "InviteSlugEmptyError",
                    "BadRequestError",
                }
                if exc_name in not_found_errors:
                    raise TelegramFolderNotFoundError(MSG_TELEGRAM_FOLDER_NOT_FOUND) from exc
                logger.warning("Telegram folder import failed: %s", exc_name)
                raise TelegramDiscoveryUnavailableError(MSG_TELEGRAM_DISCOVERY_UNAVAILABLE) from exc
            finally:
                try:
                    await asyncio.wait_for(
                        client.disconnect(),
                        timeout=TG_DISCOVERY_DISCONNECT_TIMEOUT_SECONDS,
                    )
                except Exception:
                    pass

        raw_title = getattr(invite, "title", None)
        if hasattr(raw_title, "text"):
            folder_title = str(raw_title.text).strip() or "Папка Telegram"
        else:
            folder_title = str(raw_title or "Папка Telegram").strip() or "Папка Telegram"

        raw_chats = list(getattr(invite, "chats", None) or [])
        raw_users = list(getattr(invite, "users", None) or [])

        candidates: list[RawCatalogEntry] = []
        seen: set[str] = set()
        skipped = len(raw_users)

        for entity in raw_chats:
            if not is_public_broadcast_channel(entity):
                skipped += 1
                continue
            entry = _entity_to_entry(entity)
            if entry.external_id in seen:
                continue
            seen.add(entry.external_id)
            candidates.append(entry)

        return TelegramFolderImportResult(
            folder_title=folder_title[:255],
            items=candidates,
            skipped_non_channel_count=skipped,
        )
