"""Тесты многоленточной синхронизации Habr (5 разновидностей RSS-лент)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.connectors.habr.client import HabrClient
from app.core.safe_http import InvalidRssPayloadError
from app.models.enums import SourceType
from app.services import source_sync
from app.services.habr import HabrService

HABR_ALL_FIVE_FEEDS = [
    ("habr:articles", "https://habr.com/ru/rss/articles/"),
    ("habr:hub:python", "https://habr.com/ru/rss/hubs/python/articles/"),
    ("habr:user:some_author", "https://habr.com/ru/rss/users/some_author/publications/articles/"),
    ("habr:company:yandex", "https://habr.com/ru/rss/companies/yandex/articles/"),
    ("habr:flow:develop", "https://habr.com/ru/rss/flows/develop/articles/"),
]


def _build_rss(items: list[tuple[str, str]]) -> bytes:
    entries = []
    for title, link in items:
        entries.append(
            f"""
            <item>
              <title>{title}</title>
              <link>{link}</link>
              <description><![CDATA[<p>Описание {title}</p>]]></description>
              <dc:creator xmlns:dc="http://purl.org/dc/elements/1.1/">author_name</dc:creator>
              <pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate>
              <category>Python</category>
              <category>Backend</category>
              <category>RSS</category>
              <category>Habr</category>
            </item>
            """
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<rss version=\"2.0\"><channel><title>Habr Feed</title>"
        + "".join(entries)
        + "</channel></rss>"
    ).encode("utf-8")


@pytest.mark.parametrize(("ext_id", "rss_url"), HABR_ALL_FIVE_FEEDS)
def test_fetch_rss_feed_supports_all_five_canonical_urls(monkeypatch, ext_id, rss_url):
    recorded: list[httpx.Request] = []
    payload = _build_rss(
        [
            ("Обычная статья", "https://habr.com/ru/articles/1001/"),
            ("Статья компании", "https://habr.com/ru/companies/yandex/articles/2002/"),
            ("Легаси пост", "https://habr.com/ru/post/3003/"),
            ("Дубликат статьи", "https://habr.com/ru/articles/1001/?utm_source=rss"),
            ("Нестатья", "https://habr.com/ru/news/4004/"),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "application/xml; charset=utf-8"},
            content=payload,
        )

    real_async_client = httpx.AsyncClient

    def patched_async_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_async_client)

    result = asyncio.run(HabrClient().fetch_rss_feed(rss_url, limit=150))

    assert len(recorded) == 1, ext_id
    req = recorded[0]
    assert req.url.path == httpx.URL(rss_url).path
    assert req.url.params["with_hubs"] == "true"
    assert req.url.params["with_tags"] == "true"
    assert req.url.params["limit"] == "100"

    assert result["articleIds"] == ["1001", "2002", "3003"]
    assert set(result["articleRefs"]) == {"1001", "2002", "3003"}
    assert result["articleRefs"]["2002"]["titleHtml"] == "Статья компании"
    assert result["articleRefs"]["1001"]["author"] == {"alias": "author_name"}
    assert result["articleRefs"]["2002"]["author"] == {"alias": "author_name"}
    assert result["articleRefs"]["3003"]["author"] == {"alias": "author_name"}
    assert len(result["articleRefs"]["1001"]["hubs"]) == 3
    assert result["articleRefs"]["1001"]["tags"] == [{"titleHtml": "Habr"}]


def test_parse_rss_payload_extracts_dc_creator_with_root_namespace():
    payload = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<channel><title>Habr Feed</title>"
        "<item>"
        "<title>Статья</title>"
        "<link>https://habr.com/ru/articles/9001/</link>"
        "<description><![CDATA[<p>Текст</p>]]></description>"
        "<dc:creator>root_ns_author</dc:creator>"
        "<pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate>"
        "</item>"
        "</channel></rss>"
    ).encode()

    result = HabrClient._parse_rss_payload(payload)
    assert result["articleIds"] == ["9001"]
    assert result["articleRefs"]["9001"]["author"] == {"alias": "root_ns_author"}


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://habr.com/ru/news/",
        "https://habr.com/ru/articles/12345/",
        "https://habr.com/ru/hubs/python/articles/",
        "https://habr.com/en/rss/articles/",
        "https://evil.example/ru/rss/articles/",
    ],
)
def test_fetch_rss_feed_rejects_unsupported_urls(bad_url):
    with pytest.raises(ValueError, match="Unsupported Habr RSS URL"):
        asyncio.run(HabrClient().fetch_rss_feed(bad_url))


def test_fetch_rss_feed_rejects_invalid_limit():
    with pytest.raises(ValueError, match="limit must be >= 1"):
        asyncio.run(HabrClient().fetch_rss_feed(HabrClient.RSS_URL, limit=0))


def test_fetch_rss_feed_rejects_html_and_xxe_payload(monkeypatch):
    real_async_client = httpx.AsyncClient

    def html_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=b"<html><body>captcha</body></html>",
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(
            *args, transport=httpx.MockTransport(html_handler), **kwargs
        ),
    )
    with pytest.raises(InvalidRssPayloadError):
        asyncio.run(HabrClient().fetch_rss_feed(HabrClient.RSS_URL))

    xxe_payload = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b"<rss><channel><item><title>&xxe;</title>"
        b"<link>https://habr.com/ru/articles/1/</link></item></channel></rss>"
    )

    def xxe_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/xml"},
            content=xxe_payload,
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(
            *args, transport=httpx.MockTransport(xxe_handler), **kwargs
        ),
    )
    with pytest.raises(InvalidRssPayloadError):
        asyncio.run(HabrClient().fetch_rss_feed(HabrClient.RSS_URL))


def test_habr_service_persists_overlapping_articles_across_distinct_sources():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE sources ("
                "id INTEGER PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL, "
                "canonical_url TEXT NOT NULL, external_id TEXT, "
                "last_synced_at DATETIME, created_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE feed_items ("
                "id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, external_id TEXT NOT NULL, "
                "title TEXT, body_text TEXT NOT NULL, original_url TEXT NOT NULL, "
                "author TEXT, published_at DATETIME, raw_payload JSON, "
                "content_hash TEXT, summary TEXT, importance_score REAL, "
                "collected_at DATETIME, processing_status TEXT, "
                "comment_refresh_stage INTEGER, "
                "last_comments_synced_at DATETIME, updated_at DATETIME, created_at DATETIME, "
                "UNIQUE (source_id, external_id))"
            )
        )
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url, external_id) VALUES "
                "(1, 'habr', 'Habr', 'https://habr.com/ru/rss/articles/', 'habr:articles'), "
                "(2, 'habr', 'Habr · Хаб python', "
                "'https://habr.com/ru/rss/hubs/python/articles/', 'habr:hub:python')"
            )
        )

    factory = sessionmaker(bind=engine)
    rss_calls: list[tuple[str, int | None]] = []

    class FakeClient:
        clean_html = staticmethod(HabrClient.clean_html)
        extract_image_urls = staticmethod(HabrClient.extract_image_urls)

        async def get_articles_page(self, **_kwargs):
            raise AssertionError("kek/v2/articles must not be called for RSS source sync")

        async def fetch_rss_feed(self, rss_url, *, limit=None):
            rss_calls.append((rss_url, limit))
            return {
                "articleIds": ["555"],
                "articleRefs": {
                    "555": {
                        "id": "555",
                        "titleHtml": "Общая статья",
                        "textHtml": "<p>Лид статьи</p>",
                        "author": {"alias": "alice"},
                        "timePublished": datetime(2026, 12, 21, 10, 0, tzinfo=UTC).isoformat(),
                    }
                },
            }

        async def get_full_article_html(self, article_id):
            return f"<p>Полный текст {article_id}</p>"

    with factory() as session:
        res_general = asyncio.run(
            HabrService(session, FakeClient()).sync_publications(
                limit=5,
                source_id=1,
                rss_url="https://habr.com/ru/rss/articles/",
            )
        )
    with factory() as session:
        res_hub = asyncio.run(
            HabrService(session, FakeClient()).sync_publications(
                limit=5,
                source_id=2,
                rss_url="https://habr.com/ru/rss/hubs/python/articles/",
            )
        )
    with factory() as session:
        res_hub_repeat = asyncio.run(
            HabrService(session, FakeClient()).sync_publications(
                limit=5,
                source_id=2,
                rss_url="https://habr.com/ru/rss/hubs/python/articles/",
            )
        )

    assert res_general.fetched == 1 and res_general.saved == 1 and res_general.skipped == 0
    assert res_hub.fetched == 1 and res_hub.saved == 1 and res_hub.skipped == 0
    assert res_hub_repeat.fetched == 1 and res_hub_repeat.saved == 0 and res_hub_repeat.skipped == 1
    assert rss_calls == [
        ("https://habr.com/ru/rss/articles/", 5),
        ("https://habr.com/ru/rss/hubs/python/articles/", 5),
        ("https://habr.com/ru/rss/hubs/python/articles/", 5),
    ]

    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT source_id, external_id FROM feed_items ORDER BY source_id")
        ).all()
    assert rows == [(1, "555"), (2, "555")]
    engine.dispose()


def test_habr_service_validates_source_id_and_rss_url_arguments():
    dummy_db = SimpleNamespace()
    service = HabrService(dummy_db, SimpleNamespace())

    with pytest.raises(ValueError, match="together"):
        asyncio.run(service.sync_publications(source_id=1))
    with pytest.raises(ValueError, match="together"):
        asyncio.run(service.sync_publications(rss_url=HabrClient.RSS_URL))
    with pytest.raises(ValueError, match="Unsupported Habr RSS URL"):
        asyncio.run(service.sync_publications(source_id=1, rss_url="https://habr.com/ru/news/"))


@pytest.mark.parametrize(("ext_id", "rss_url"), HABR_ALL_FIVE_FEEDS)
def test_source_sync_dispatches_all_five_habr_feeds(monkeypatch, ext_id, rss_url):
    source = SimpleNamespace(
        id=77,
        type=SourceType.HABR,
        canonical_url=rss_url,
        external_id=ext_id,
    )
    calls: list[tuple[int | None, int | None, str | None]] = []

    class DummySession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, _model, source_id):
            return source if source_id == 77 else None

    class FakeHabrService:
        def __init__(self, _session):
            pass

        async def sync_publications(self, limit=None, *, source_id=None, rss_url=None):
            calls.append((limit, source_id, rss_url))
            return SimpleNamespace(fetched=2, saved=2)

    monkeypatch.setattr(source_sync, "HabrService", FakeHabrService)

    result = asyncio.run(source_sync.sync_source(77, session_factory=DummySession, limit=10))
    assert result.status == "collected"
    assert calls == [(10, 77, rss_url)]
