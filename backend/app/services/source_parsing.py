"""Единый синтаксический парсер и канонизатор ссылок источников (4 платформы)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import SplitResult, urlsplit

from app.connectors.base import InvalidSourceError
from app.connectors.telegram.client import (
    TELEGRAM_HOSTS,
    normalize_channel_source,
)
from app.connectors.telegram.errors import TelegramChannelAccessError
from app.connectors.youtube.urls import (
    YOUTUBE_HOSTS,
    canonical_channel_url,
    parse_channel_url,
)
from app.models.enums import SourceType
from app.services.reddit import normalize_subreddit

MAX_SOURCE_INPUT_LENGTH = 4096

HABR_HOSTS = frozenset({"habr.com", "www.habr.com", "m.habr.com"})
REDDIT_HOSTS = frozenset(
    {
        "reddit.com",
        "www.reddit.com",
        "old.reddit.com",
        "new.reddit.com",
        "m.reddit.com",
        "sh.reddit.com",
        "np.reddit.com",
    }
)
REDDIT_SHORT_HOSTS = frozenset({"redd.it", "www.redd.it"})
YOUTUBE_SHORT_HOSTS = frozenset({"youtu.be", "www.youtu.be"})

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_SCHEME_PREFIX_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_MARKED_CHANNEL_ID_RE = re.compile(r"^-100[0-9]+$")
_BARE_WORD_RE = re.compile(r"^[A-Za-z0-9_]+$")
_HABR_SLUG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
_DIGITS_RE = re.compile(r"^[0-9]+$")
_HABR_CANONICAL_RSS_RE = re.compile(
    r"^https://habr\.com/ru/rss/(?:"
    r"articles/"
    r"|hubs/[a-z0-9_][a-z0-9_.-]{0,127}/articles/"
    r"|users/[a-z0-9_][a-z0-9_.-]{0,127}/publications/articles/"
    r"|companies/[a-z0-9_][a-z0-9_.-]{0,127}/articles/"
    r"|flows/[a-z0-9_][a-z0-9_.-]{0,127}/articles/"
    r")$"
)

_REDDIT_SORT_TAILS = frozenset({"hot", "new", "top", "rising", "best", "controversial", "about"})
_HABR_FEED_TAILS = frozenset({"articles", "top", "all", "best"})
_HABR_USER_PUBLICATION_TAILS = frozenset({"articles", "all"})
_HABR_USER_DIRECT_TAILS = frozenset({"articles", "posts"})
_HABR_USER_REJECT_TABS = frozenset(
    {"comments", "bookmarks", "favorites", "followers", "following", "news"}
)
_HABR_COMPANY_REJECT_TABS = frozenset({"news", "vacancies", "workers", "fans"})
_HABR_HUB_REJECT_TABS = frozenset({"news", "authors", "companies"})
_HABR_FLOW_REJECT_TABS = frozenset({"news", "hubs", "authors", "companies"})
_HABR_UNSUPPORTED_ROOTS = frozenset({"search", "sandbox", "settings", "auth"})

MSG_EMPTY = "Укажите ссылку на источник."
MSG_INVALID_FORMAT = (
    "Некорректный формат ссылки. Укажите публичную ссылку Telegram, Habr, Reddit или YouTube."
)
MSG_UNSUPPORTED_DOMAIN = (
    "Неподдерживаемая ссылка. Поддерживаются только Telegram, Habr, Reddit и YouTube."
)
MSG_PLATFORM_MISMATCH = "Ссылка не соответствует выбранной платформе."
MSG_TELEGRAM_BARE_WORD = (
    "Чтобы добавить Telegram-канал по имени, укажите его через @ "
    "(например, @durov) или ссылку https://t.me/durov."
)
MSG_TELEGRAM_INVITE = (
    "Пригласительные ссылки Telegram не поддерживаются. "
    "Укажите публичный канал вида @username или https://t.me/username."
)
MSG_TELEGRAM_INVALID = (
    "Некорректная ссылка на канал Telegram. Укажите публичный канал вида "
    "@username или https://t.me/username (5–32 символа, начинается с латинской буквы)."
)
MSG_HABR_STANDALONE = (
    "Отдельные статьи Habr нельзя отслеживать как источник. Укажите общую ленту, "
    "хаб (/hubs/...), автора (/users/...), блог компании (/companies/...) или поток (/flows/...)."
)
MSG_HABR_NEWS = (
    "Лента новостей Habr не поддерживается. "
    "Укажите общую ленту статей, хаб, автора, блог компании или поток."
)
MSG_HABR_UNSUPPORTED = (
    "Эта страница Habr не поддерживается как лента. "
    "Поддерживаются общая лента, хабы, авторы, блоги компаний и потоки."
)
MSG_REDDIT_SHORT_LINK = (
    "Короткие ссылки redd.it не содержат названия сабреддита. "
    "Откройте пост и скопируйте ссылку вида https://www.reddit.com/r/name/."
)
MSG_REDDIT_INVALID = (
    "Некорректная ссылка Reddit. "
    "Укажите сабреддит вида r/name или ссылку https://www.reddit.com/r/name/."
)
MSG_YOUTUBE_CHANNELS_ONLY = (
    "Для YouTube поддерживаются только ссылки на каналы "
    "(например, youtube.com/@handle или youtube.com/channel/UC...)."
)

VerificationKind = Literal["none", "youtube_channel", "habr_rss", "telegram_channel"]


class SourceParsingError(ValueError):
    """Ошибка синтаксической валидации ссылки источника (HTTP 422)."""


@dataclass(frozen=True)
class ParsedSource:
    """Результат локального разбора и канонизации ссылки источника."""

    platform: SourceType
    canonical_url: str | None
    external_id: str | None
    default_name: str
    verification_kind: VerificationKind
    lookup_url: str | None = None
    cache_key: str | None = None


def _prevalidate_raw(raw_url: str) -> str:
    if not isinstance(raw_url, str):
        raise SourceParsingError(MSG_EMPTY)
    if len(raw_url) > MAX_SOURCE_INPUT_LENGTH:
        raise SourceParsingError(MSG_INVALID_FORMAT)
    value = raw_url.strip()
    if not value:
        raise SourceParsingError(MSG_EMPTY)
    if _CONTROL_CHARS_RE.search(value) or "\\" in value:
        raise SourceParsingError(MSG_INVALID_FORMAT)
    return value


def _split_and_validate_http_url(value: str) -> SplitResult:
    if "://" in value:
        candidate = value
    else:
        scheme_match = _SCHEME_PREFIX_RE.match(value)
        if scheme_match is not None:
            prefix = scheme_match.group(1).lower()
            rest = value[scheme_match.end() :]
            # Разрешаем только host:port/... (не схемы вроде javascript: или file:)
            if not (rest[:1].isdigit() or prefix in {"http", "https"}):
                raise SourceParsingError(MSG_INVALID_FORMAT)
        candidate = f"https://{value}"

    try:
        parsed = urlsplit(candidate)
    except ValueError as exc:
        raise SourceParsingError(MSG_INVALID_FORMAT) from exc
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise SourceParsingError(MSG_INVALID_FORMAT)
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise SourceParsingError(MSG_INVALID_FORMAT)
    try:
        port = parsed.port
    except ValueError as exc:
        raise SourceParsingError(MSG_INVALID_FORMAT) from exc

    allowed_port = port is None or (scheme == "https" and port == 443) or (
        scheme == "http" and port == 80
    )
    if not allowed_port:
        raise SourceParsingError(MSG_INVALID_FORMAT)
    if not parsed.hostname:
        raise SourceParsingError(MSG_INVALID_FORMAT)
    return parsed


def _is_valid_habr_slug(slug: str) -> bool:
    if not slug or slug in {".", ".."} or ".." in slug:
        return False
    return bool(_HABR_SLUG_RE.fullmatch(slug))


def _habr_articles_source() -> ParsedSource:
    external_id = "habr:articles"
    rss_url = "https://habr.com/ru/rss/articles/"
    return ParsedSource(
        platform=SourceType.HABR,
        canonical_url=rss_url,
        external_id=external_id,
        default_name="Habr",
        verification_kind="habr_rss",
        lookup_url=rss_url,
        cache_key=f"upivo:src:habr:v1:{external_id}",
    )


def _habr_feed_source(kind: str, slug: str, rss_path: str, default_name: str) -> ParsedSource:
    external_id = f"habr:{kind}:{slug}"
    rss_url = f"https://habr.com{rss_path}"
    return ParsedSource(
        platform=SourceType.HABR,
        canonical_url=rss_url,
        external_id=external_id,
        default_name=default_name,
        verification_kind="habr_rss",
        lookup_url=rss_url,
        cache_key=f"upivo:src:habr:v1:{external_id}",
    )


def _parse_habr_parts(parts: list[str], *, from_rss: bool) -> ParsedSource:
    if not parts:
        return _habr_articles_source()

    head = parts[0].lower()

    if head == "news":
        raise SourceParsingError(MSG_HABR_NEWS)
    if head == "post":
        if from_rss:
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        raise SourceParsingError(MSG_HABR_STANDALONE)
    if head in _HABR_UNSUPPORTED_ROOTS:
        raise SourceParsingError(MSG_HABR_UNSUPPORTED)

    if head == "articles":
        if len(parts) == 1:
            return _habr_articles_source()
        second = parts[1].lower()
        if second == "news":
            raise SourceParsingError(MSG_HABR_NEWS)
        if _DIGITS_RE.fullmatch(second):
            raise SourceParsingError(MSG_HABR_STANDALONE)
        if second in {"top", "all"}:
            return _habr_articles_source()
        raise SourceParsingError(MSG_HABR_UNSUPPORTED)

    if head == "all":
        if len(parts) == 1 or parts[1].lower() in {"top", "all", "best"}:
            return _habr_articles_source()
        raise SourceParsingError(MSG_HABR_UNSUPPORTED)

    if head == "best" and from_rss and len(parts) == 1:
        return _habr_articles_source()

    if head == "feed" and not from_rss and len(parts) == 1:
        return _habr_articles_source()

    if head in {"hubs", "hub"}:
        if len(parts) < 2:
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        raw_slug = parts[1]
        if not _is_valid_habr_slug(raw_slug):
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        slug = raw_slug.lower()
        if len(parts) >= 3:
            sub = parts[2].lower()
            if sub == "news":
                raise SourceParsingError(MSG_HABR_NEWS)
            if sub in _HABR_HUB_REJECT_TABS or sub not in _HABR_FEED_TAILS:
                raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        return _habr_feed_source(
            "hub",
            slug,
            f"/ru/rss/hubs/{slug}/articles/",
            f"Habr · Хаб {slug}",
        )

    if head == "users":
        if len(parts) < 2:
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        raw_login = parts[1]
        if not _is_valid_habr_slug(raw_login):
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        login = raw_login.lower()
        if len(parts) == 2:
            pass
        elif len(parts) == 3:
            sub = parts[2].lower()
            if sub == "news":
                raise SourceParsingError(MSG_HABR_NEWS)
            if sub == "publications" or sub in _HABR_USER_DIRECT_TAILS:
                pass
            elif sub in _HABR_USER_REJECT_TABS:
                raise SourceParsingError(MSG_HABR_UNSUPPORTED)
            else:
                raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        elif len(parts) == 4:
            sub = parts[2].lower()
            tail = parts[3].lower()
            if sub == "publications" and tail in _HABR_USER_PUBLICATION_TAILS:
                pass
            elif sub == "news" or tail == "news":
                raise SourceParsingError(MSG_HABR_NEWS)
            else:
                raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        else:
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        return _habr_feed_source(
            "user",
            login,
            f"/ru/rss/users/{login}/publications/articles/",
            f"Habr · @{login}",
        )

    if head in {"companies", "company"}:
        if len(parts) < 2:
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        raw_slug = parts[1]
        if not _is_valid_habr_slug(raw_slug):
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        slug = raw_slug.lower()
        if len(parts) >= 3:
            sub = parts[2].lower()
            if sub == "news":
                raise SourceParsingError(MSG_HABR_NEWS)
            if sub in _HABR_COMPANY_REJECT_TABS:
                raise SourceParsingError(MSG_HABR_UNSUPPORTED)
            if sub == "profile":
                if len(parts) > 3:
                    raise SourceParsingError(MSG_HABR_UNSUPPORTED)
            elif sub == "blog":
                if len(parts) == 4 and not _DIGITS_RE.fullmatch(parts[3]):
                    raise SourceParsingError(MSG_HABR_UNSUPPORTED)
                if len(parts) > 4:
                    raise SourceParsingError(MSG_HABR_UNSUPPORTED)
            elif sub == "articles":
                if len(parts) >= 4:
                    fourth = parts[3].lower()
                    if not (_DIGITS_RE.fullmatch(fourth) or fourth in _HABR_FEED_TAILS):
                        raise SourceParsingError(MSG_HABR_UNSUPPORTED)
            else:
                raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        return _habr_feed_source(
            "company",
            slug,
            f"/ru/rss/companies/{slug}/articles/",
            f"Habr · {slug}",
        )

    if head == "flows":
        if len(parts) < 2:
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        raw_slug = parts[1]
        if not _is_valid_habr_slug(raw_slug):
            raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        slug = raw_slug.lower()
        if len(parts) >= 3:
            sub = parts[2].lower()
            if sub == "news":
                raise SourceParsingError(MSG_HABR_NEWS)
            if sub in _HABR_FLOW_REJECT_TABS or sub not in _HABR_FEED_TAILS:
                raise SourceParsingError(MSG_HABR_UNSUPPORTED)
        return _habr_feed_source(
            "flow",
            slug,
            f"/ru/rss/flows/{slug}/articles/",
            f"Habr · Поток {slug}",
        )

    raise SourceParsingError(MSG_HABR_UNSUPPORTED)


def parse_telegram_source(raw_url: str) -> ParsedSource:
    """Разбирает ссылку Telegram, @username или marked ID -100... без сетевых вызовов."""
    value = _prevalidate_raw(raw_url)
    if (
        value.startswith("+")
        or value.lower() == "joinchat"
        or value.lower().startswith("joinchat/")
    ):
        raise SourceParsingError(MSG_TELEGRAM_INVITE)

    if "/" in value or "://" in value:
        parsed = _split_and_validate_http_url(value)
        host = (parsed.hostname or "").lower()
        if host not in TELEGRAM_HOSTS:
            raise SourceParsingError(MSG_UNSUPPORTED_DOMAIN)
        parts = [part for part in parsed.path.split("/") if part]
        if parts and (parts[0].startswith("+") or parts[0].lower() == "joinchat"):
            raise SourceParsingError(MSG_TELEGRAM_INVITE)

    try:
        normalized = normalize_channel_source(value, allow_bare_username=False)
    except TelegramChannelAccessError as exc:
        if str(exc).startswith("Invite links are not accepted"):
            raise SourceParsingError(MSG_TELEGRAM_INVITE) from exc
        if (
            not value.startswith("@")
            and "/" not in value
            and "://" not in value
            and not _MARKED_CHANNEL_ID_RE.fullmatch(value)
            and _BARE_WORD_RE.fullmatch(value)
        ):
            raise SourceParsingError(MSG_TELEGRAM_BARE_WORD) from exc
        raise SourceParsingError(MSG_TELEGRAM_INVALID) from exc

    if isinstance(normalized, int):
        marked_str = str(normalized)
        return ParsedSource(
            platform=SourceType.TELEGRAM,
            canonical_url=marked_str,
            external_id=marked_str,
            default_name=marked_str,
            verification_kind="none",
        )

    username_lower = normalized.lower()
    canonical_url = f"https://t.me/{username_lower}"
    return ParsedSource(
        platform=SourceType.TELEGRAM,
        canonical_url=canonical_url,
        external_id=username_lower,
        default_name=f"@{username_lower}",
        verification_kind="telegram_channel",
        lookup_url=canonical_url,
        cache_key=f"upivo:src:tg:v1:{username_lower}",
    )


def parse_habr_source(raw_url: str) -> ParsedSource:
    """Разбирает ссылку Habr в одну из 5 поддерживаемых RSS-лент (с нормализацией /ru/)."""
    value = _prevalidate_raw(raw_url)
    parsed = _split_and_validate_http_url(value)
    host = (parsed.hostname or "").lower()
    if host not in HABR_HOSTS:
        raise SourceParsingError(MSG_UNSUPPORTED_DOMAIN)

    parts = [part for part in parsed.path.split("/") if part]
    if parts and parts[0].lower() in {"ru", "en"}:
        parts = parts[1:]

    if parts and parts[0].lower() == "rss":
        return _parse_habr_parts(parts[1:], from_rss=True)
    return _parse_habr_parts(parts, from_rss=False)


def _extract_reddit_subreddit_from_parts(parts: list[str]) -> str:
    if len(parts) < 2 or parts[0].lower() != "r":
        raise SourceParsingError(MSG_REDDIT_INVALID)

    if len(parts) == 2:
        pass
    elif len(parts) == 3 and parts[2].lower() in _REDDIT_SORT_TAILS:
        pass
    elif len(parts) >= 3 and parts[2].lower() == "wiki":
        pass
    elif len(parts) >= 4 and parts[2].lower() == "comments" and parts[3]:
        pass
    elif len(parts) == 4 and parts[2].lower() == "s" and parts[3]:
        pass
    else:
        raise SourceParsingError(MSG_REDDIT_INVALID)
    return parts[1]


def parse_reddit_source(raw_url: str) -> ParsedSource:
    """Разбирает ссылку или шорткод Reddit (r/<name>) в канонический сабреддит."""
    value = _prevalidate_raw(raw_url)

    stripped_shorthand = value.lstrip("/")
    if "://" not in value and stripped_shorthand.lower().startswith("r/"):
        path_only = urlsplit(stripped_shorthand).path
        parts = [part for part in path_only.split("/") if part]
        candidate = _extract_reddit_subreddit_from_parts(parts)
    else:
        parsed = _split_and_validate_http_url(value)
        host = (parsed.hostname or "").lower()
        if host in REDDIT_SHORT_HOSTS:
            raise SourceParsingError(MSG_REDDIT_SHORT_LINK)
        if host not in REDDIT_HOSTS:
            raise SourceParsingError(MSG_UNSUPPORTED_DOMAIN)

        parts = [part for part in parsed.path.split("/") if part]
        candidate = _extract_reddit_subreddit_from_parts(parts)

    try:
        subreddit = normalize_subreddit(f"r/{candidate}")
    except ValueError as exc:
        raise SourceParsingError(MSG_REDDIT_INVALID) from exc

    return ParsedSource(
        platform=SourceType.REDDIT,
        canonical_url=f"https://www.reddit.com/r/{subreddit}/",
        external_id=subreddit,
        default_name=f"r/{subreddit}",
        verification_kind="none",
    )


def parse_youtube_source(raw_url: str) -> ParsedSource:
    """Разбирает ссылку на YouTube-канал (UC.../RSS без сети, @handle/c/user с проверкой)."""
    value = _prevalidate_raw(raw_url)
    parsed = _split_and_validate_http_url(value)
    host = (parsed.hostname or "").lower()
    if host in YOUTUBE_SHORT_HOSTS:
        raise SourceParsingError(MSG_YOUTUBE_CHANNELS_ONLY)
    if host not in YOUTUBE_HOSTS:
        raise SourceParsingError(MSG_UNSUPPORTED_DOMAIN)

    try:
        yt = parse_channel_url(value)
    except InvalidSourceError as exc:
        raise SourceParsingError(MSG_YOUTUBE_CHANNELS_ONLY) from exc

    if yt.channel_id is not None:
        return ParsedSource(
            platform=SourceType.YOUTUBE,
            canonical_url=canonical_channel_url(yt.channel_id),
            external_id=yt.channel_id,
            default_name=yt.channel_id,
            verification_kind="none",
        )

    lookup_parts = [part for part in urlsplit(yt.lookup_url).path.split("/") if part]
    if len(lookup_parts) == 1 and lookup_parts[0].startswith("@"):
        handle = lookup_parts[0][1:]
        kind = "handle"
        value_lower = handle.lower()
        default_name = f"@{handle}"
    elif len(lookup_parts) == 2 and lookup_parts[0] in {"c", "user"}:
        kind = lookup_parts[0]
        raw_name = lookup_parts[1]
        value_lower = raw_name.lower()
        default_name = raw_name
    else:
        raise SourceParsingError(MSG_YOUTUBE_CHANNELS_ONLY)

    return ParsedSource(
        platform=SourceType.YOUTUBE,
        canonical_url=None,
        external_id=None,
        default_name=default_name,
        verification_kind="youtube_channel",
        lookup_url=yt.lookup_url,
        cache_key=f"upivo:src:yt:v1:{kind}:{value_lower}",
    )


def parse_source_input(
    raw_url: str, *, expected_platform: SourceType | None = None
) -> ParsedSource:
    """Автоматически определяет платформу, валидирует и канонизирует ссылку источника."""
    value = _prevalidate_raw(raw_url)

    if _MARKED_CHANNEL_ID_RE.fullmatch(value):
        result = parse_telegram_source(value)
    elif value.startswith("@") and "/" not in value and "://" not in value and not any(
        ch.isspace() for ch in value
    ):
        result = parse_telegram_source(value)
    elif "://" not in value and value.lstrip("/").lower().startswith("r/"):
        result = parse_reddit_source(value)
    elif (
        value.startswith("+")
        or value.lower() == "joinchat"
        or value.lower().startswith("joinchat/")
    ):
        raise SourceParsingError(MSG_TELEGRAM_INVITE)
    elif "/" in value or "://" in value or "." in value or ":" in value:
        parsed_url = _split_and_validate_http_url(value)
        host = (parsed_url.hostname or "").lower()
        if host in TELEGRAM_HOSTS:
            result = parse_telegram_source(value)
        elif host in HABR_HOSTS:
            result = parse_habr_source(value)
        elif host in REDDIT_HOSTS:
            result = parse_reddit_source(value)
        elif host in REDDIT_SHORT_HOSTS:
            raise SourceParsingError(MSG_REDDIT_SHORT_LINK)
        elif host in YOUTUBE_HOSTS:
            result = parse_youtube_source(value)
        elif host in YOUTUBE_SHORT_HOSTS:
            raise SourceParsingError(MSG_YOUTUBE_CHANNELS_ONLY)
        else:
            raise SourceParsingError(MSG_UNSUPPORTED_DOMAIN)
    elif _BARE_WORD_RE.fullmatch(value):
        raise SourceParsingError(MSG_TELEGRAM_BARE_WORD)
    else:
        raise SourceParsingError(MSG_INVALID_FORMAT)

    if expected_platform is not None and result.platform != expected_platform:
        raise SourceParsingError(MSG_PLATFORM_MISMATCH)
    return result


def is_supported_habr_rss_url(url: str) -> bool:
    """Проверяет, что строка является каноническим URL одной из 5 RSS-лент Habr."""
    if not isinstance(url, str):
        return False
    value = url.strip()
    if not value or _CONTROL_CHARS_RE.search(value) or "\\" in value:
        return False
    return bool(_HABR_CANONICAL_RSS_RE.fullmatch(value))
