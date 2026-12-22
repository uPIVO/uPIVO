"""Кэшируемая, лимитируемая и SSRF-защищённая проверка источников Telegram, YouTube и Habr."""

from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Literal

from redis.exceptions import RedisError

from app.connectors.youtube.urls import (
    CHANNEL_ID_RE,
    YOUTUBE_HOSTS,
    canonical_channel_url,
    extract_channel_id,
)
from app.core.config import get_settings
from app.core.rate_limit import check_rate_limit
from app.core.redis import get_redis_client
from app.core.safe_http import (
    InvalidRssPayloadError,
    SafeHTTPError,
    parse_safe_xml,
    safe_fetch_bounded,
)
from app.models.enums import SourceType

logger = logging.getLogger(__name__)

SANITIZED_503_MESSAGE = (
    "Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту."
)
HABR_NOT_FOUND_MESSAGE = (
    "Лента Habr не найдена или недоступна по этой ссылке. "
    "Проверьте название хаба, автора, компании или потока."
)
YOUTUBE_NOT_FOUND_MESSAGE = "YouTube-канал не найден. Проверьте ссылку на канал."
TELEGRAM_PERSONAL_USER_MESSAGE = (
    "Личные аккаунты Telegram не поддерживаются. Укажите ссылку на публичный Telegram-канал."
)
TELEGRAM_BOT_MESSAGE = (
    "Боты Telegram не поддерживаются. Укажите ссылку на публичный Telegram-канал."
)
TELEGRAM_GROUP_MESSAGE = (
    "Группы и супергруппы Telegram не поддерживаются. Укажите ссылку на публичный Telegram-канал."
)
TELEGRAM_NOT_FOUND_MESSAGE = "Telegram-канал не найден. Проверьте ссылку на канал."
TELEGRAM_REJECTION_MESSAGES: dict[str, str] = {
    "personal_user": TELEGRAM_PERSONAL_USER_MESSAGE,
    "bot": TELEGRAM_BOT_MESSAGE,
    "group_or_supergroup": TELEGRAM_GROUP_MESSAGE,
    "not_found": TELEGRAM_NOT_FOUND_MESSAGE,
}

HABR_HOSTS = frozenset({"habr.com", "www.habr.com", "m.habr.com"})
TELEGRAM_WEB_HOSTS = frozenset({"t.me", "telegram.me"})

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
YOUTUBE_HEADERS = {
    "User-Agent": _USER_AGENT,
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
    "Accept-Encoding": "identity",
    "Cookie": "SOCS=CAI",
}
HABR_HEADERS = {
    "User-Agent": _USER_AGENT,
    "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.1",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
    "Accept-Encoding": "identity",
}
TELEGRAM_HEADERS = {
    "User-Agent": _USER_AGENT,
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "identity",
}

_OG_TITLE_RE = re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
    re.I,
)
_OG_TITLE_REV_RE = re.compile(
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']',
    re.I,
)
_META_TITLE_RE = re.compile(
    r'<meta[^>]+name=["\']title["\'][^>]+content=["\']([^"\']+)["\']',
    re.I,
)
_HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_HABR_PREFIX_RE = re.compile(r"^(?:Хабр|Habr)\s*/\s*", re.I)
_WHITESPACE_RE = re.compile(r"\s+")
_TG_SUBSCRIBERS_RE = re.compile(r"\bsubscribers?\b")
_TG_MEMBERS_RE = re.compile(r"\bmembers?\b")
_HTML_VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_MAX_NAME_LENGTH = 255

TelegramEntityKind = Literal[
    "broadcast_channel",
    "personal_user",
    "bot",
    "group_or_supergroup",
    "not_found",
    "unavailable",
]


@dataclass(frozen=True)
class TelegramPageInspection:
    """Результат классификации публичной веб-страницы Telegram (t.me/<username>)."""

    kind: TelegramEntityKind
    title: str | None = None


@dataclass(frozen=True)
class AuthUser:
    """Аутентифицированный пользователь для ключа квоты проверок."""

    user_id: int


@dataclass(frozen=True)
class GuestIP:
    """Неаутентифицированный клиент для ключа квоты проверок по IP."""

    ip: str


RateLimitActor = AuthUser | GuestIP


@dataclass(frozen=True)
class ResolvedSourceIdentity:
    """Подтверждённая каноническая идентичность источника."""

    platform: SourceType
    canonical_url: str
    external_id: str
    name: str


class SourceVerificationError(Exception):
    """Базовая ошибка верификации источника."""


class SourceRateLimitError(SourceVerificationError):
    """Превышена квота проверок источников (HTTP 429)."""

    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        super().__init__(
            f"Слишком много проверок источников. Попробуйте снова через "
            f"{self.retry_after_seconds} сек."
        )


class SourceVerificationNotFoundError(SourceVerificationError):
    """Источник не существует или вернул невалидный формат (HTTP 422)."""


class SourceVerificationUnavailableError(SourceVerificationError):
    """Внешняя проверка временно недоступна или заблокирована (HTTP 503)."""


def enforce_guest_preview_rate_limit(client_ip: str) -> None:
    """Применяет грубый лимит всех запросов POST /api/sources/preview от гостя по IP."""
    settings = get_settings()
    result = check_rate_limit(
        f"upivo:rl:src_preview:ip:{client_ip}",
        limit=settings.source_preview_guest_ip_rate_limit_per_min,
        window_seconds=60,
    )
    if not result.allowed:
        raise SourceRateLimitError(result.retry_after_seconds)


def _enforce_verify_rate_limit(actor: RateLimitActor) -> None:
    settings = get_settings()
    if isinstance(actor, AuthUser):
        key = f"upivo:rl:src_verify:user:{actor.user_id}"
        limit = settings.source_verify_user_rate_limit_per_min
    else:
        key = f"upivo:rl:src_verify:ip:{actor.ip}"
        limit = settings.source_verify_guest_ip_rate_limit_per_min

    result = check_rate_limit(key, limit=limit, window_seconds=60)
    if not result.allowed:
        raise SourceRateLimitError(result.retry_after_seconds)


def _read_cache(cache_key: str | None) -> dict[str, Any] | None:
    if not cache_key:
        return None
    try:
        raw = get_redis_client().get(cache_key)
    except (RedisError, OSError):
        logger.warning("Redis недоступен при чтении кэша проверки источников.")
        return None
    if not raw or not isinstance(raw, str):
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _write_cache(
    cache_key: str | None,
    payload: dict[str, str],
    *,
    ttl_seconds: int | None = None,
) -> None:
    if not cache_key:
        return
    ttl = get_settings().source_verify_cache_ttl_seconds if ttl_seconds is None else ttl_seconds
    try:
        get_redis_client().set(cache_key, json.dumps(payload, ensure_ascii=False), ex=ttl)
    except (RedisError, OSError):
        logger.warning("Redis недоступен при записи кэша проверки источников.")


def _clean_youtube_title(raw_title: str | None) -> str:
    if not raw_title:
        return ""
    text = html.unescape(raw_title)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if text.endswith(" - YouTube"):
        text = text[: -len(" - YouTube")].strip()
    return text[:_MAX_NAME_LENGTH]


def _extract_youtube_title(page_html: str) -> str:
    for pattern in (_OG_TITLE_RE, _OG_TITLE_REV_RE, _META_TITLE_RE, _HTML_TITLE_RE):
        match = pattern.search(page_html)
        if match:
            cleaned = _clean_youtube_title(match.group(1))
            if cleaned:
                return cleaned
    return ""


def _clean_habr_title(raw_title: str | None) -> str:
    if not raw_title:
        return ""
    text = _WHITESPACE_RE.sub(" ", html.unescape(raw_title)).strip()
    text = _HABR_PREFIX_RE.sub("", text).strip()
    return text[:_MAX_NAME_LENGTH]


class _YouTubeEarlyStop:
    """Линейный O(N) сканер чанков YouTube HTML для остановки чтения после ID и title."""

    _OVERLAP = 2048
    _SCAN_STEP = 2048

    def __init__(self) -> None:
        self._last_len = 0
        self._channel_id: str | None = None
        self._has_title = False

    def __call__(self, chunk_buffer: bytes | bytearray) -> bool:
        buf_len = len(chunk_buffer)
        if buf_len < 256:
            return False
        if self._last_len > 0 and buf_len - self._last_len < self._SCAN_STEP:
            return False
        start = max(0, self._last_len - self._OVERLAP)
        window = bytes(chunk_buffer[start:buf_len]).decode("utf-8", errors="ignore")
        self._last_len = buf_len
        if self._channel_id is None:
            self._channel_id = extract_channel_id(window)
        if not self._has_title:
            self._has_title = bool(_extract_youtube_title(window))
        return self._channel_id is not None and self._has_title


def _resolve_youtube(parsed: Any, *, actor: RateLimitActor) -> ResolvedSourceIdentity:
    cached = _read_cache(parsed.cache_key)
    if cached is not None:
        cached_id = cached.get("channel_id")
        if isinstance(cached_id, str) and CHANNEL_ID_RE.fullmatch(cached_id):
            cached_title = cached.get("title")
            name = (
                cached_title[:_MAX_NAME_LENGTH]
                if isinstance(cached_title, str) and cached_title.strip()
                else parsed.default_name
            )
            return ResolvedSourceIdentity(
                platform=SourceType.YOUTUBE,
                canonical_url=canonical_channel_url(cached_id),
                external_id=cached_id,
                name=name,
            )

    _enforce_verify_rate_limit(actor)

    lookup_url = parsed.lookup_url or ""
    try:
        response = safe_fetch_bounded(
            lookup_url,
            allowed_hosts=YOUTUBE_HOSTS,
            headers=YOUTUBE_HEADERS,
            early_stop=_YouTubeEarlyStop(),
            read_body_only_on_200=True,
        )
    except SafeHTTPError as exc:
        raise SourceVerificationUnavailableError(SANITIZED_503_MESSAGE) from exc

    if response.status_code in (404, 410):
        raise SourceVerificationNotFoundError(YOUTUBE_NOT_FOUND_MESSAGE)
    if response.status_code != 200:
        raise SourceVerificationUnavailableError(SANITIZED_503_MESSAGE)

    page_html = response.body.decode("utf-8", errors="replace")
    channel_id = extract_channel_id(page_html, response.final_url)
    if not channel_id:
        raise SourceVerificationNotFoundError(YOUTUBE_NOT_FOUND_MESSAGE)

    title = _extract_youtube_title(page_html)
    name = title or parsed.default_name
    _write_cache(parsed.cache_key, {"channel_id": channel_id, "title": title})
    return ResolvedSourceIdentity(
        platform=SourceType.YOUTUBE,
        canonical_url=canonical_channel_url(channel_id),
        external_id=channel_id,
        name=name,
    )


def _resolve_habr_rss(parsed: Any, *, actor: RateLimitActor) -> ResolvedSourceIdentity:
    external_id = str(parsed.external_id)
    rss_url = str(parsed.canonical_url)

    cached = _read_cache(parsed.cache_key)
    if cached is not None:
        cached_url = cached.get("rss_url")
        if isinstance(cached_url, str) and cached_url:
            cached_title = cached.get("title")
            if external_id == "habr:articles":
                name = "Habr"
            elif isinstance(cached_title, str) and cached_title.strip():
                name = cached_title[:_MAX_NAME_LENGTH]
            else:
                name = parsed.default_name
            return ResolvedSourceIdentity(
                platform=SourceType.HABR,
                canonical_url=cached_url,
                external_id=external_id,
                name=name,
            )

    _enforce_verify_rate_limit(actor)

    try:
        response = safe_fetch_bounded(
            rss_url,
            allowed_hosts=HABR_HOSTS,
            headers=HABR_HEADERS,
            read_body_only_on_200=True,
        )
    except SafeHTTPError as exc:
        raise SourceVerificationUnavailableError(SANITIZED_503_MESSAGE) from exc

    if response.status_code in (404, 410):
        raise SourceVerificationNotFoundError(HABR_NOT_FOUND_MESSAGE)
    if response.status_code != 200:
        raise SourceVerificationUnavailableError(SANITIZED_503_MESSAGE)

    content_type = response.headers.get("content-type", "").lower()
    if "text/html" in content_type or "application/xhtml" in content_type:
        raise SourceVerificationNotFoundError(HABR_NOT_FOUND_MESSAGE)

    try:
        root = parse_safe_xml(response.body)
    except InvalidRssPayloadError as exc:
        raise SourceVerificationNotFoundError(HABR_NOT_FOUND_MESSAGE) from exc

    channel = root.find("channel")
    raw_title = channel.findtext("title") if channel is not None else None
    cleaned_title = _clean_habr_title(raw_title)
    name = "Habr" if external_id == "habr:articles" else (cleaned_title or parsed.default_name)

    _write_cache(parsed.cache_key, {"rss_url": rss_url, "title": name})
    return ResolvedSourceIdentity(
        platform=SourceType.HABR,
        canonical_url=rss_url,
        external_id=external_id,
        name=name,
    )


class _TelegramPageParser(HTMLParser):
    """Извлекает структурные маркеры t.me/<username> без регулярных выражений по HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.has_page_wrap = False
        self.has_page_icon = False
        self.action_buttons: list[str] = []
        self._title_depth = 0
        self._title_captured = False
        self._title_parts: list[str] = []
        self._extra_depth = 0
        self._extra_captured = False
        self._extra_parts: list[str] = []
        self._button_depth = 0
        self._current_button_parts: list[str] = []

    def _record_markers(self, attrs: list[tuple[str, str | None]]) -> set[str]:
        class_value = ""
        for key, value in attrs:
            if key == "class" and value:
                class_value = value
                break
        classes = set(class_value.split())
        if "tgme_page_wrap" in classes:
            self.has_page_wrap = True
        if "tgme_page_icon" in classes:
            self.has_page_icon = True
        return classes

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = self._record_markers(attrs)
        if tag.lower() in _HTML_VOID_ELEMENTS:
            return
        if self._title_depth > 0:
            self._title_depth += 1
        elif "tgme_page_title" in classes and not self._title_captured:
            self._title_depth = 1

        if self._extra_depth > 0:
            self._extra_depth += 1
        elif "tgme_page_extra" in classes and not self._extra_captured:
            self._extra_depth = 1

        if self._button_depth > 0:
            self._button_depth += 1
        elif "tgme_action_button_new" in classes:
            self._button_depth = 1
            self._current_button_parts = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record_markers(attrs)

    def handle_data(self, data: str) -> None:
        if self._title_depth > 0:
            self._title_parts.append(data)
        if self._extra_depth > 0:
            self._extra_parts.append(data)
        if self._button_depth > 0:
            self._current_button_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in _HTML_VOID_ELEMENTS:
            return
        if self._title_depth > 0:
            self._title_depth -= 1
            if self._title_depth == 0:
                self._title_captured = True
        if self._extra_depth > 0:
            self._extra_depth -= 1
            if self._extra_depth == 0:
                self._extra_captured = True
        if self._button_depth > 0:
            self._button_depth -= 1
            if self._button_depth == 0:
                button_text = _WHITESPACE_RE.sub(" ", "".join(self._current_button_parts)).strip()
                if button_text:
                    self.action_buttons.append(button_text.lower())
                self._current_button_parts = []

    @property
    def page_title(self) -> str:
        return _WHITESPACE_RE.sub(" ", "".join(self._title_parts)).strip()

    @property
    def page_extra(self) -> str:
        return _WHITESPACE_RE.sub(" ", "".join(self._extra_parts)).strip()


def classify_telegram_public_page(page_html: str) -> TelegramPageInspection:
    """Классифицирует HTML-страницу t.me/<username> по структурным маркерам."""
    parser = _TelegramPageParser()
    parser.feed(page_html)
    parser.close()
    if parser._current_button_parts:
        trailing = _WHITESPACE_RE.sub(" ", "".join(parser._current_button_parts)).strip()
        if trailing:
            parser.action_buttons.append(trailing.lower())

    if not parser.has_page_wrap:
        return TelegramPageInspection(kind="unavailable")

    page_title = parser.page_title
    page_extra = parser.page_extra

    if not page_title:
        if parser.has_page_icon and not page_extra:
            return TelegramPageInspection(kind="not_found")
        return TelegramPageInspection(kind="unavailable")

    page_extra_lower = page_extra.lower()
    if any(btn == "start bot" for btn in parser.action_buttons) or (
        "monthly users" in page_extra_lower
    ):
        return TelegramPageInspection(kind="bot")

    if _TG_SUBSCRIBERS_RE.search(page_extra_lower):
        return TelegramPageInspection(
            kind="broadcast_channel",
            title=page_title[:_MAX_NAME_LENGTH],
        )

    if _TG_MEMBERS_RE.search(page_extra_lower):
        return TelegramPageInspection(kind="group_or_supergroup")

    if page_extra.startswith("@"):
        return TelegramPageInspection(kind="personal_user")

    return TelegramPageInspection(kind="unavailable")


def inspect_telegram_public_page(username: str) -> TelegramPageInspection:
    """Загружает https://t.me/<username> через safe_fetch_bounded и классифицирует страницу."""
    clean_username = username.strip().lstrip("@").lower()
    lookup_url = f"https://t.me/{clean_username}"
    try:
        response = safe_fetch_bounded(
            lookup_url,
            allowed_hosts=TELEGRAM_WEB_HOSTS,
            headers=TELEGRAM_HEADERS,
            read_body_only_on_200=True,
        )
    except SafeHTTPError:
        return TelegramPageInspection(kind="unavailable")

    if response.status_code != 200:
        return TelegramPageInspection(kind="unavailable")

    page_html = response.body.decode("utf-8", errors="replace")
    return classify_telegram_public_page(page_html)


def _resolve_telegram_channel(parsed: Any, *, actor: RateLimitActor) -> ResolvedSourceIdentity:
    username = str(parsed.external_id)
    canonical_url = str(parsed.canonical_url)

    cached = _read_cache(parsed.cache_key)
    if cached is not None:
        status = cached.get("status")
        if status == "broadcast_channel":
            cached_title = cached.get("title")
            name = (
                cached_title[:_MAX_NAME_LENGTH]
                if isinstance(cached_title, str) and cached_title.strip()
                else str(parsed.default_name)
            )
            return ResolvedSourceIdentity(
                platform=SourceType.TELEGRAM,
                canonical_url=canonical_url,
                external_id=username,
                name=name,
            )
        if status == "rejected":
            kind = cached.get("kind")
            if isinstance(kind, str) and kind in TELEGRAM_REJECTION_MESSAGES:
                raise SourceVerificationNotFoundError(TELEGRAM_REJECTION_MESSAGES[kind])

    _enforce_verify_rate_limit(actor)

    inspection = inspect_telegram_public_page(username)
    if inspection.kind == "broadcast_channel":
        title = (inspection.title or "").strip()[:_MAX_NAME_LENGTH]
        name = title or str(parsed.default_name)
        _write_cache(parsed.cache_key, {"status": "broadcast_channel", "title": title})
        return ResolvedSourceIdentity(
            platform=SourceType.TELEGRAM,
            canonical_url=canonical_url,
            external_id=username,
            name=name,
        )

    if inspection.kind in TELEGRAM_REJECTION_MESSAGES:
        _write_cache(
            parsed.cache_key,
            {"status": "rejected", "kind": inspection.kind},
            ttl_seconds=get_settings().source_verify_negative_cache_ttl_seconds,
        )
        raise SourceVerificationNotFoundError(TELEGRAM_REJECTION_MESSAGES[inspection.kind])

    raise SourceVerificationUnavailableError(SANITIZED_503_MESSAGE)


def verify_and_resolve_source(parsed: Any, *, actor: RateLimitActor) -> ResolvedSourceIdentity:
    """Проверяет источник (кэш -> квота на промахе -> безопасный HTTP) и возвращает итог."""
    kind = parsed.verification_kind
    if kind == "none":
        return ResolvedSourceIdentity(
            platform=parsed.platform,
            canonical_url=str(parsed.canonical_url),
            external_id=str(parsed.external_id),
            name=str(parsed.default_name),
        )
    if kind == "youtube_channel":
        return _resolve_youtube(parsed, actor=actor)
    if kind == "habr_rss":
        return _resolve_habr_rss(parsed, actor=actor)
    if kind == "telegram_channel":
        return _resolve_telegram_channel(parsed, actor=actor)
    raise SourceVerificationUnavailableError(SANITIZED_503_MESSAGE)
