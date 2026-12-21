"""Parse and validate public YouTube channel URLs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from app.connectors.base import InvalidSourceError

YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
    }
)
CHANNEL_ID_RE = re.compile(r"^UC[\w-]{22}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
CHANNEL_TABS = frozenset(
    {
        "about",
        "community",
        "courses",
        "featured",
        "live",
        "playlists",
        "podcasts",
        "posts",
        "releases",
        "search",
        "shorts",
        "store",
        "streams",
        "videos",
    }
)
REJECT_FIRST_SEGMENTS = frozenset(
    {
        "clip",
        "embed",
        "feed",
        "hashtag",
        "live",
        "playlist",
        "redirect",
        "results",
        "shop",
        "shorts",
        "watch",
    }
)
RSS_CHANNEL_RE = re.compile(r"feeds/videos\.xml\?channel_id=(UC[\w-]{22})", re.I)
CANONICAL_CHANNEL_RE = re.compile(r"/channel/(UC[\w-]{22})", re.I)
EXTERNAL_ID_RE = re.compile(r'"externalId"\s*:\s*"(UC[\w-]{22})"')


@dataclass(frozen=True)
class ParsedChannelUrl:
    raw: str
    channel_id: str | None
    lookup_url: str


def rss_url(channel_id: str) -> str:
    return f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"


def canonical_channel_url(channel_id: str) -> str:
    return f"https://www.youtube.com/channel/{channel_id}"


def parse_channel_url(url: str) -> ParsedChannelUrl:
    text = (url or "").strip()
    if not text:
        raise InvalidSourceError("YouTube channel URL is empty")
    if _CONTROL_CHARS_RE.search(text) or "\\" in text:
        raise InvalidSourceError("YouTube channel URL contains invalid characters")

    candidate = text if "://" in text else f"https://{text}"
    parsed = urlsplit(candidate)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise InvalidSourceError("Expected an HTTP(S) YouTube channel URL")

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise InvalidSourceError("YouTube channel URL must not contain userinfo")

    try:
        port = parsed.port
    except ValueError as exc:
        raise InvalidSourceError("YouTube channel URL contains an invalid port") from exc

    allowed_port = port is None or (scheme == "https" and port == 443) or (
        scheme == "http" and port == 80
    )
    if not allowed_port:
        raise InvalidSourceError("YouTube channel URL must not specify a non-standard port")

    host = (parsed.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        raise InvalidSourceError(
            "Expected a public YouTube channel URL on youtube.com "
            "(not a search, playlist, video, or third-party link)"
        )

    parts = [segment for segment in (parsed.path or "/").split("/") if segment]
    query = parse_qs(parsed.query)
    if not parts:
        raise InvalidSourceError("Expected a public YouTube channel URL, not the YouTube homepage")

    first = parts[0].lower()
    if len(parts) == 2 and first == "feeds" and parts[1].lower() == "videos.xml":
        channel_ids = query.get("channel_id") or []
        if len(channel_ids) == 1 and CHANNEL_ID_RE.fullmatch(channel_ids[0]):
            channel_id = channel_ids[0]
            return ParsedChannelUrl(
                raw=text,
                channel_id=channel_id,
                lookup_url=canonical_channel_url(channel_id),
            )
        raise InvalidSourceError("Invalid YouTube RSS channel URL")

    if first == "feeds":
        raise InvalidSourceError(
            "Expected a public YouTube channel URL, not a search, playlist, or video link"
        )
    if first in REJECT_FIRST_SEGMENTS or "search_query" in query:
        raise InvalidSourceError(
            "Expected a public YouTube channel URL, not a search, playlist, or video link"
        )
    if "list" in query and first != "channel":
        raise InvalidSourceError("Expected a public YouTube channel URL, not a playlist link")

    if len(parts) >= 2 and parts[-1].lower() in CHANNEL_TABS:
        parts = parts[:-1]

    if first == "channel":
        if len(parts) != 2:
            raise InvalidSourceError(
                "Expected a public YouTube channel URL such as "
                "https://www.youtube.com/@handle or /channel/UC..."
            )
        channel_id = parts[1]
        if not CHANNEL_ID_RE.fullmatch(channel_id):
            raise InvalidSourceError(f"Invalid YouTube channel id: {channel_id}")
        return ParsedChannelUrl(
            raw=text,
            channel_id=channel_id,
            lookup_url=canonical_channel_url(channel_id),
        )

    if parts[0].startswith("@") and len(parts[0]) > 1:
        if len(parts) != 1 or any(ch.isspace() for ch in parts[0]):
            raise InvalidSourceError(
                "Expected a public YouTube channel URL such as "
                "https://www.youtube.com/@handle or /channel/UC..."
            )
        handle = parts[0]
        return ParsedChannelUrl(
            raw=text,
            channel_id=None,
            lookup_url=f"https://www.youtube.com/{handle}",
        )

    if first in {"c", "user"}:
        if len(parts) != 2 or any(ch.isspace() for ch in parts[1]):
            raise InvalidSourceError(
                "Expected a public YouTube channel URL such as "
                "https://www.youtube.com/@handle or /channel/UC..."
            )
        return ParsedChannelUrl(
            raw=text,
            channel_id=None,
            lookup_url=f"https://www.youtube.com/{first}/{parts[1]}",
        )

    raise InvalidSourceError(
        "Expected a public YouTube channel URL such as "
        "https://www.youtube.com/@handle or /channel/UC..."
    )


def extract_channel_id(html: str, final_url: str | None = None) -> str | None:
    if final_url:
        parsed = urlsplit(final_url)
        host = (parsed.hostname or "").lower()
        if not parsed.netloc or host in YOUTUBE_HOSTS:
            match = CANONICAL_CHANNEL_RE.search(parsed.path or "")
            if match and CHANNEL_ID_RE.fullmatch(match.group(1)):
                return match.group(1)
    for pattern in (RSS_CHANNEL_RE, CANONICAL_CHANNEL_RE, EXTERNAL_ID_RE):
        match = pattern.search(html or "")
        if match and CHANNEL_ID_RE.fullmatch(match.group(1)):
            return match.group(1)
    return None
