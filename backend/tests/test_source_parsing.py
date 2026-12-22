"""Табличные тесты единого синтаксического парсера и канонизатора ссылок (4 платформы)."""

from __future__ import annotations

import pytest

from app.connectors.telegram.client import normalize_channel_source
from app.connectors.telegram.errors import TelegramChannelAccessError
from app.models.enums import SourceType
from app.services.source_parsing import (
    MSG_EMPTY,
    MSG_HABR_NEWS,
    MSG_HABR_STANDALONE,
    MSG_HABR_UNSUPPORTED,
    MSG_INVALID_FORMAT,
    MSG_PLATFORM_MISMATCH,
    MSG_REDDIT_INVALID,
    MSG_REDDIT_SHORT_LINK,
    MSG_TELEGRAM_BARE_WORD,
    MSG_TELEGRAM_INVALID,
    MSG_TELEGRAM_INVITE,
    MSG_UNSUPPORTED_DOMAIN,
    MSG_YOUTUBE_CHANNELS_ONLY,
    SourceParsingError,
    is_supported_habr_rss_url,
    parse_source_input,
)

CHANNEL_ID = "UC_x5XG1OV2P6uZZ5FSM9Ttw"


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "canonical_url", "external_id", "default_name"),
    [
        ("@Durov", "https://t.me/durov", "durov", "@durov"),
        ("  @My_Channel_1  ", "https://t.me/my_channel_1", "my_channel_1", "@my_channel_1"),
        ("https://t.me/Durov", "https://t.me/durov", "durov", "@durov"),
        ("https://www.t.me/s/Durov", "https://t.me/durov", "durov", "@durov"),
        ("http://telegram.me/Durov", "https://t.me/durov", "durov", "@durov"),
        ("https://www.telegram.me/s/Durov/12345?single", "https://t.me/durov", "durov", "@durov"),
        ("t.me/Durov/99?comment=12#frag", "https://t.me/durov", "durov", "@durov"),
        ("https://t.me/s/Durov/777", "https://t.me/durov", "durov", "@durov"),
        ("https://t.me:443/Durov", "https://t.me/durov", "durov", "@durov"),
        ("http://t.me:80/Durov", "https://t.me/durov", "durov", "@durov"),
    ],
)
def test_parse_telegram_public_variants_require_verification(
    raw, canonical_url, external_id, default_name
):
    parsed = parse_source_input(raw)
    assert parsed.platform is SourceType.TELEGRAM
    assert parsed.canonical_url == canonical_url
    assert parsed.external_id == external_id
    assert parsed.default_name == default_name
    assert parsed.verification_kind == "telegram_channel"
    assert parsed.lookup_url == canonical_url
    assert parsed.cache_key == f"upivo:src:tg:v1:{external_id}"


@pytest.mark.parametrize(
    ("raw", "canonical_url", "external_id", "default_name"),
    [
        ("-1001234567890", "-1001234567890", "-1001234567890", "-1001234567890"),
        ("-1000123456789", "-1000123456789", "-1000123456789", "-1000123456789"),
        ("https://t.me/c/123456789", "-1000123456789", "-1000123456789", "-1000123456789"),
        (
            "https://t.me/c/123456789/42?single",
            "-1000123456789",
            "-1000123456789",
            "-1000123456789",
        ),
        ("t.me/c/234567890/55", "-1000234567890", "-1000234567890", "-1000234567890"),
    ],
)
def test_parse_telegram_private_ids_skip_public_verification(
    raw, canonical_url, external_id, default_name
):
    parsed = parse_source_input(raw)
    assert parsed.platform is SourceType.TELEGRAM
    assert parsed.canonical_url == canonical_url
    assert parsed.external_id == external_id
    assert parsed.default_name == default_name
    assert parsed.verification_kind == "none"
    assert parsed.lookup_url is None
    assert parsed.cache_key is None


def test_parse_telegram_variants_share_canonical_cache_key():
    variants = [
        "@ChannelName",
        "https://t.me/channelname",
        "https://t.me/s/channelname/123",
        "https://telegram.me/ChannelName",
    ]
    parsed_items = [parse_source_input(item) for item in variants]
    assert {item.cache_key for item in parsed_items} == {"upivo:src:tg:v1:channelname"}
    assert {item.lookup_url for item in parsed_items} == {"https://t.me/channelname"}


@pytest.mark.parametrize(
    ("raw", "expected_message"),
    [
        ("durov", MSG_TELEGRAM_BARE_WORD),
        ("https://t.me/+invitehash", MSG_TELEGRAM_INVITE),
        ("https://t.me/joinchat/invitehash", MSG_TELEGRAM_INVITE),
        ("+invitehash", MSG_TELEGRAM_INVITE),
        ("joinchat/invitehash", MSG_TELEGRAM_INVITE),
        ("https://t.me/addstickers/my_pack", MSG_TELEGRAM_INVALID),
        ("https://t.me/share/url?url=https://example.com", MSG_TELEGRAM_INVALID),
        ("https://t.me/proxy?server=1.1.1.1", MSG_TELEGRAM_INVALID),
        ("https://t.me/iv?url=https://example.com", MSG_TELEGRAM_INVALID),
        ("https://t.me/boost/channel", MSG_TELEGRAM_INVALID),
        ("@addstickers", MSG_TELEGRAM_INVALID),
        ("@joinchat", MSG_TELEGRAM_INVALID),
        ("@abcd", MSG_TELEGRAM_INVALID),
        ("@1abcde", MSG_TELEGRAM_INVALID),
        ("@_abcde", MSG_TELEGRAM_INVALID),
        ("@" + "a" * 33, MSG_TELEGRAM_INVALID),
        ("https://t.me/durov/extra", MSG_TELEGRAM_INVALID),
        ("https://t.me/s/durov/extra", MSG_TELEGRAM_INVALID),
        ("https://t.me/durov/12/34", MSG_TELEGRAM_INVALID),
        ("https://t.me/c/123456789/abc", MSG_TELEGRAM_INVALID),
        ("https://t.me/c/0/12", MSG_TELEGRAM_INVALID),
        ("-100123456789", MSG_TELEGRAM_INVALID),
    ],
)
def test_parse_telegram_rejects_invalid_variants(raw, expected_message):
    with pytest.raises(SourceParsingError) as exc_info:
        parse_source_input(raw)
    assert str(exc_info.value) == expected_message


def test_normalize_channel_source_preserves_bare_username_flag():
    assert normalize_channel_source("example", allow_bare_username=True) == "example"
    assert normalize_channel_source("example") == "example"
    assert normalize_channel_source("https://t.me/s/example/42") == "example"
    assert normalize_channel_source("https://t.me/c/123456789/7") == -1000123456789
    with pytest.raises(TelegramChannelAccessError):
        normalize_channel_source("example", allow_bare_username=False)
    with pytest.raises(TelegramChannelAccessError):
        normalize_channel_source("https://t.me/boost/example")


# ---------------------------------------------------------------------------
# Habr (all 5 feed varieties + locale normalization + rejections)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "external_id", "canonical_url", "default_name"),
    [
        ("https://habr.com/", "habr:articles", "https://habr.com/ru/rss/articles/", "Habr"),
        ("habr.com", "habr:articles", "https://habr.com/ru/rss/articles/", "Habr"),
        (
            "https://habr.com/en/articles/",
            "habr:articles",
            "https://habr.com/ru/rss/articles/",
            "Habr",
        ),
        (
            "https://m.habr.com/ru/articles/top/daily/?fl=en&hl=en",
            "habr:articles",
            "https://habr.com/ru/rss/articles/",
            "Habr",
        ),
        ("https://habr.com/ru/all/", "habr:articles", "https://habr.com/ru/rss/articles/", "Habr"),
        ("https://habr.com/ru/feed/", "habr:articles", "https://habr.com/ru/rss/articles/", "Habr"),
        (
            "https://habr.com/ru/rss/all/",
            "habr:articles",
            "https://habr.com/ru/rss/articles/",
            "Habr",
        ),
        (
            "https://habr.com/ru/rss/best/",
            "habr:articles",
            "https://habr.com/ru/rss/articles/",
            "Habr",
        ),
        (
            "https://www.habr.com/en/rss/articles/top/weekly/",
            "habr:articles",
            "https://habr.com/ru/rss/articles/",
            "Habr",
        ),
        (
            "https://habr.com/ru/hubs/Python/articles/",
            "habr:hub:python",
            "https://habr.com/ru/rss/hubs/python/articles/",
            "Habr · Хаб python",
        ),
        (
            "habr.com/en/hubs/machine_learning/top/daily/?utm_source=test",
            "habr:hub:machine_learning",
            "https://habr.com/ru/rss/hubs/machine_learning/articles/",
            "Habr · Хаб machine_learning",
        ),
        (
            "https://habr.com/ru/hub/python/",
            "habr:hub:python",
            "https://habr.com/ru/rss/hubs/python/articles/",
            "Habr · Хаб python",
        ),
        (
            "https://habr.com/ru/rss/hubs/python/articles/?fl=ru",
            "habr:hub:python",
            "https://habr.com/ru/rss/hubs/python/articles/",
            "Habr · Хаб python",
        ),
        (
            "https://habr.com/ru/users/Some_Author/",
            "habr:user:some_author",
            "https://habr.com/ru/rss/users/some_author/publications/articles/",
            "Habr · @some_author",
        ),
        (
            "https://habr.com/en/users/some.author/publications/all/",
            "habr:user:some.author",
            "https://habr.com/ru/rss/users/some.author/publications/articles/",
            "Habr · @some.author",
        ),
        (
            "https://habr.com/ru/users/author/posts/",
            "habr:user:author",
            "https://habr.com/ru/rss/users/author/publications/articles/",
            "Habr · @author",
        ),
        (
            "https://habr.com/ru/rss/users/author/publications/articles/",
            "habr:user:author",
            "https://habr.com/ru/rss/users/author/publications/articles/",
            "Habr · @author",
        ),
        (
            "https://habr.com/ru/companies/yandex/articles/",
            "habr:company:yandex",
            "https://habr.com/ru/rss/companies/yandex/articles/",
            "Habr · yandex",
        ),
        (
            "https://habr.com/ru/companies/yandex/articles/123456/",
            "habr:company:yandex",
            "https://habr.com/ru/rss/companies/yandex/articles/",
            "Habr · yandex",
        ),
        (
            "https://habr.com/en/company/yandex/blog/654321/",
            "habr:company:yandex",
            "https://habr.com/ru/rss/companies/yandex/articles/",
            "Habr · yandex",
        ),
        (
            "https://habr.com/ru/companies/yandex/profile/",
            "habr:company:yandex",
            "https://habr.com/ru/rss/companies/yandex/articles/",
            "Habr · yandex",
        ),
        (
            "https://habr.com/ru/flows/develop/",
            "habr:flow:develop",
            "https://habr.com/ru/rss/flows/develop/articles/",
            "Habr · Поток develop",
        ),
        (
            "https://habr.com/en/flows/backend/top/weekly/",
            "habr:flow:backend",
            "https://habr.com/ru/rss/flows/backend/articles/",
            "Habr · Поток backend",
        ),
        (
            "https://habr.com/ru/rss/flows/develop/articles/",
            "habr:flow:develop",
            "https://habr.com/ru/rss/flows/develop/articles/",
            "Habr · Поток develop",
        ),
    ],
)
def test_parse_habr_all_five_feed_kinds(raw, external_id, canonical_url, default_name):
    parsed = parse_source_input(raw)
    assert parsed.platform is SourceType.HABR
    assert parsed.external_id == external_id
    assert parsed.canonical_url == canonical_url
    assert parsed.default_name == default_name
    assert parsed.verification_kind == "habr_rss"
    assert parsed.lookup_url == canonical_url
    assert parsed.cache_key == f"upivo:src:habr:v1:{external_id}"
    assert is_supported_habr_rss_url(canonical_url) is True


@pytest.mark.parametrize(
    ("raw", "expected_message"),
    [
        ("https://habr.com/ru/articles/123456/", MSG_HABR_STANDALONE),
        ("https://habr.com/en/post/987654/", MSG_HABR_STANDALONE),
        ("https://habr.com/ru/news/", MSG_HABR_NEWS),
        ("https://habr.com/ru/rss/news/", MSG_HABR_NEWS),
        ("https://habr.com/ru/companies/yandex/news/", MSG_HABR_NEWS),
        ("https://habr.com/ru/hubs/python/news/", MSG_HABR_NEWS),
        ("https://habr.com/ru/flows/develop/news/", MSG_HABR_NEWS),
        ("https://habr.com/ru/users/author/comments/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/users/author/bookmarks/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/users/author/favorites/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/users/author/followers/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/companies/yandex/vacancies/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/companies/yandex/workers/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/hubs/python/authors/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/hubs/python/companies/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/flows/develop/hubs/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/hubs/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/users/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/companies/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/flows/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/search/?q=python", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/sandbox/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/settings/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/auth/", MSG_HABR_UNSUPPORTED),
        ("https://habr.com/ru/hubs/a..b/", MSG_HABR_UNSUPPORTED),
    ],
)
def test_parse_habr_rejects_unsupported_paths(raw, expected_message):
    with pytest.raises(SourceParsingError) as exc_info:
        parse_source_input(raw)
    assert str(exc_info.value) == expected_message


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://habr.com/ru/rss/articles/", True),
        ("https://habr.com/ru/rss/hubs/python/articles/", True),
        ("https://habr.com/ru/rss/users/some_user/publications/articles/", True),
        ("https://habr.com/ru/rss/companies/yandex/articles/", True),
        ("https://habr.com/ru/rss/flows/develop/articles/", True),
        ("https://habr.com/ru/rss/news/", False),
        ("https://habr.com/ru/hubs/python/articles/", False),
        ("https://habr.com/en/rss/articles/", False),
        ("https://habr.com/ru/rss/articles/?foo=bar", False),
        ("https://example.com/ru/rss/articles/", False),
    ],
)
def test_is_supported_habr_rss_url(url, expected):
    assert is_supported_habr_rss_url(url) is expected


# ---------------------------------------------------------------------------
# Reddit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "subreddit"),
    [
        ("r/Python", "python"),
        ("r/python/top", "python"),
        ("r/python?t=week", "python"),
        ("/r/learnpython/", "learnpython"),
        ("https://reddit.com/r/Python", "python"),
        ("https://www.reddit.com/r/Python/hot/", "python"),
        ("https://old.reddit.com/r/Python/new/?count=25", "python"),
        ("https://new.reddit.com/r/Python/top/?t=week", "python"),
        ("https://m.reddit.com/r/Python/rising", "python"),
        ("https://sh.reddit.com/r/Python/best", "python"),
        ("https://np.reddit.com/r/Python/controversial", "python"),
        ("https://www.reddit.com/r/Python/about/", "python"),
        ("https://www.reddit.com/r/Python/wiki/index", "python"),
        ("https://www.reddit.com/r/Python/comments/abc123/some_title/", "python"),
        ("https://www.reddit.com/r/Python/s/XyZ123share", "python"),
        ("reddit.com/r/Python_Devs/", "python_devs"),
    ],
)
def test_parse_reddit_valid_variants(raw, subreddit):
    parsed = parse_source_input(raw)
    assert parsed.platform is SourceType.REDDIT
    assert parsed.canonical_url == f"https://www.reddit.com/r/{subreddit}/"
    assert parsed.external_id == subreddit
    assert parsed.default_name == f"r/{subreddit}"
    assert parsed.verification_kind == "none"
    assert parsed.cache_key is None


@pytest.mark.parametrize(
    ("raw", "expected_message"),
    [
        ("https://redd.it/abc123", MSG_REDDIT_SHORT_LINK),
        ("redd.it/xyz", MSG_REDDIT_SHORT_LINK),
        ("https://www.reddit.com/u/spez", MSG_REDDIT_INVALID),
        ("https://www.reddit.com/user/spez", MSG_REDDIT_INVALID),
        ("https://www.reddit.com/user/spez/m/news", MSG_REDDIT_INVALID),
        ("https://www.reddit.com/", MSG_REDDIT_INVALID),
        ("https://www.reddit.com/search?q=python", MSG_REDDIT_INVALID),
        ("r/" + "a" * 22, MSG_REDDIT_INVALID),
        ("https://www.reddit.com/r/python/unknown_tail", MSG_REDDIT_INVALID),
        ("https://www.reddit.com/r/python/s/abc/extra", MSG_REDDIT_INVALID),
    ],
)
def test_parse_reddit_rejects_invalid_variants(raw, expected_message):
    with pytest.raises(SourceParsingError) as exc_info:
        parse_source_input(raw)
    assert str(exc_info.value) == expected_message


# ---------------------------------------------------------------------------
# YouTube
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tab",
    [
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
    ],
)
def test_parse_youtube_channel_id_with_all_14_tabs(tab):
    parsed = parse_source_input(f"https://www.youtube.com/channel/{CHANNEL_ID}/{tab}")
    assert parsed.platform is SourceType.YOUTUBE
    assert parsed.canonical_url == f"https://www.youtube.com/channel/{CHANNEL_ID}"
    assert parsed.external_id == CHANNEL_ID
    assert parsed.verification_kind == "none"
    assert parsed.cache_key is None


@pytest.mark.parametrize(
    ("raw", "lookup_url", "cache_key", "default_name"),
    [
        (
            "https://www.youtube.com/@Veritasium",
            "https://www.youtube.com/@Veritasium",
            "upivo:src:yt:v1:handle:veritasium",
            "@Veritasium",
        ),
        (
            "https://m.youtube.com/@Veritasium/posts",
            "https://www.youtube.com/@Veritasium",
            "upivo:src:yt:v1:handle:veritasium",
            "@Veritasium",
        ),
        (
            "https://music.youtube.com/@Veritasium/shorts",
            "https://www.youtube.com/@Veritasium",
            "upivo:src:yt:v1:handle:veritasium",
            "@Veritasium",
        ),
        (
            "https://youtube.com/c/GoogleDevelopers/videos",
            "https://www.youtube.com/c/GoogleDevelopers",
            "upivo:src:yt:v1:c:googledevelopers",
            "GoogleDevelopers",
        ),
        (
            "https://www.youtube.com/user/GoogleDevelopers/live",
            "https://www.youtube.com/user/GoogleDevelopers",
            "upivo:src:yt:v1:user:googledevelopers",
            "GoogleDevelopers",
        ),
    ],
)
def test_parse_youtube_handle_and_custom_urls_require_verification(
    raw, lookup_url, cache_key, default_name
):
    parsed = parse_source_input(raw)
    assert parsed.platform is SourceType.YOUTUBE
    assert parsed.canonical_url is None
    assert parsed.external_id is None
    assert parsed.default_name == default_name
    assert parsed.verification_kind == "youtube_channel"
    assert parsed.lookup_url == lookup_url
    assert parsed.cache_key == cache_key


def test_parse_youtube_rss_extracts_channel_id_without_network():
    parsed = parse_source_input(
        f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
    )
    assert parsed.platform is SourceType.YOUTUBE
    assert parsed.canonical_url == f"https://www.youtube.com/channel/{CHANNEL_ID}"
    assert parsed.external_id == CHANNEL_ID
    assert parsed.verification_kind == "none"


@pytest.mark.parametrize(
    "raw",
    [
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/8Xv5BLnXzgI",
        "https://www.youtube.com/live/8Xv5BLnXzgI",
        "https://www.youtube.com/embed/8Xv5BLnXzgI",
        "https://www.youtube.com/clip/Ugkx123",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/results?search_query=python",
        "https://www.youtube.com/",
        f"https://www.youtube.com/channel/{CHANNEL_ID}/videos/extra",
        "https://www.youtube.com/@Veritasium/extra",
        "https://www.youtube.com/c/Google/extra",
    ],
)
def test_parse_youtube_rejects_non_channel_urls(raw):
    with pytest.raises(SourceParsingError) as exc_info:
        parse_source_input(raw)
    assert str(exc_info.value) == MSG_YOUTUBE_CHANNELS_ONLY


# ---------------------------------------------------------------------------
# Общие проверки безопасности, длины и expected_platform
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected_message"),
    [
        ("", MSG_EMPTY),
        ("   \t  ", MSG_EMPTY),
        ("https://t.me/" + "a" * 4097, MSG_INVALID_FORMAT),
        ("https://t.me/du\x00rov", MSG_INVALID_FORMAT),
        ("https://t.me/du\nrov", MSG_INVALID_FORMAT),
        ("https://t.me\\@evil.com/durov", MSG_INVALID_FORMAT),
        ("javascript:alert(1)", MSG_INVALID_FORMAT),
        ("file:///etc/passwd", MSG_INVALID_FORMAT),
        ("ftp://t.me/durov", MSG_INVALID_FORMAT),
        ("data:text/plain,hello", MSG_INVALID_FORMAT),
        ("https://user:pass@t.me/durov", MSG_INVALID_FORMAT),
        ("https://t.me:8443/durov", MSG_INVALID_FORMAT),
        ("http://t.me:443/durov", MSG_INVALID_FORMAT),
        ("https://example.com/feed", MSG_UNSUPPORTED_DOMAIN),
    ],
)
def test_parse_common_rejections(raw, expected_message):
    with pytest.raises(SourceParsingError) as exc_info:
        parse_source_input(raw)
    assert str(exc_info.value) == expected_message


def test_parse_expected_platform_mismatch():
    with pytest.raises(SourceParsingError) as exc_info:
        parse_source_input("https://t.me/durov", expected_platform=SourceType.HABR)
    assert str(exc_info.value) == MSG_PLATFORM_MISMATCH
