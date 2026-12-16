import asyncio
from types import SimpleNamespace

from sqlalchemy.orm import sessionmaker

from app.connectors.habr.client import HabrClient
from app.models.enums import SourceType
from app.models.feed_item import FeedItem
from app.services import source_sync
from app.services.habr import HabrService


def test_extract_image_urls_sources_srcset_picture_and_normalization():
    article_ref = {
        "leadData": {
            "imageUrl": "//habrastorage.org/webt/cover.png",
            "textHtml": (
                '<p><img data-src="https://habrastorage.org/lead-lazy.jpg" '
                'src="data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==">'
                '<img src="/relative/ignored.png"></p>'
            ),
        },
        "textHtml": '<p><img src="https://habrastorage.org/ref-inline.png"></p>',
    }
    raw_html = """
    <div id="post-content-body">
      <p><img src="https://habrastorage.org/webt/cover.png"></p>
      <p><img srcset="//habrastorage.org/b-400.webp 400w, //habrastorage.org/b-800.webp 800w"></p>
      <picture>
        <source srcset="https://habrastorage.org/1x.webp 1x, https://habrastorage.org/2x.webp 2x">
        <img src="https://habrastorage.org/pic-fallback.jpg">
      </picture>
      <video><source srcset="https://habrastorage.org/not-an-image.mp4 1x"></video>
      <img src="javascript:alert(1)">
      <img src="data:image/png;base64,AAAA">
      <img src="images/local.jpg">
    </div>
    """

    urls = HabrClient.extract_image_urls(article_ref, raw_html=raw_html)

    assert urls == [
        "https://habrastorage.org/webt/cover.png",
        "https://habrastorage.org/lead-lazy.jpg",
        "https://habrastorage.org/ref-inline.png",
        "https://habrastorage.org/b-800.webp",
        "https://habrastorage.org/2x.webp",
        "https://habrastorage.org/pic-fallback.jpg",
    ]


def test_extract_image_urls_reads_saved_raw_payload_and_deduplicates():
    raw_payload = {
        "kind": "habr_article",
        "image_urls": [
            "//habrastorage.org/first.png",
            "https://habrastorage.org/first.png",
            "data:image/png;base64,AAAA",
            "javascript:void(0)",
            "/local/path.png",
            "https://habrastorage.org/second.jpg",
        ],
    }

    assert HabrClient.extract_image_urls(raw_payload) == [
        "https://habrastorage.org/first.png",
        "https://habrastorage.org/second.jpg",
    ]


def test_get_full_article_content_delegates_to_get_full_article_html(monkeypatch):
    client = HabrClient()

    async def fake_get_html(article_id: str) -> str:
        assert article_id == "777"
        return '<div id="post-content-body"><p>Текст <b>статьи</b></p><img src="https://habrastorage.org/a.png"></div>'

    monkeypatch.setattr(client, "get_full_article_html", fake_get_html)

    assert asyncio.run(client.get_full_article_content("777")) == "Текст статьи"


def test_habr_sync_and_media_collection_cover_only_and_body_images(monkeypatch):
    class FakeHabrClient:
        clean_html = staticmethod(HabrClient.clean_html)
        extract_image_urls = HabrClient.extract_image_urls

        async def get_articles_page(self, page=1, sort="date"):
            return {
                "articleIds": ["201", "202"],
                "articleRefs": {
                    "201": {
                        "id": "201",
                        "titleHtml": "Статья с обложкой",
                        "leadData": {
                            "imageUrl": "//habrastorage.org/cover-201.jpg",
                            "textHtml": "<p>Лид без картинок</p>",
                        },
                        "author": {"alias": "alice"},
                        "timePublished": "2026-10-07T10:00:00+00:00",
                    },
                    "202": {
                        "id": "202",
                        "titleHtml": "Статья с картинками в теле",
                        "leadData": {"textHtml": "<p>Лид</p>"},
                        "author": {"alias": "bob"},
                        "timePublished": "2026-10-07T11:00:00+00:00",
                    },
                },
            }

        async def get_full_article_html(self, article_id: str) -> str:
            if article_id == "201":
                return "<p>Полный текст без изображений</p>"
            return (
                '<p>Текст со схемой <img src="https://habrastorage.org/body-202.png"></p>'
                '<p><img data-src="//habrastorage.org/lazy-202.webp" '
                'src="data:image/gif;base64,R0lGODlh"></p>'
            )

    stored_items: list[FeedItem] = []

    class FakeSyncDb:
        def scalar(self, _statement):
            return 10

        def scalars(self, _statement):
            return SimpleNamespace(all=lambda: [])

        def add(self, item: FeedItem):
            item.id = len(stored_items) + 1
            stored_items.append(item)

        def commit(self):
            pass

    stats = asyncio.run(HabrService(FakeSyncDb(), FakeHabrClient()).sync_publications(pages=1))
    assert stats.saved == 2
    assert len(stored_items) == 2

    item_cover_only, item_body_images = stored_items
    assert item_cover_only.body_text == "Полный текст без изображений"
    assert item_cover_only.raw_payload["image_urls"] == ["https://habrastorage.org/cover-201.jpg"]
    assert item_body_images.body_text == "Текст со схемой"
    assert item_body_images.raw_payload["image_urls"] == [
        "https://habrastorage.org/body-202.png",
        "https://habrastorage.org/lazy-202.webp",
    ]

    class FakeSession:
        def __init__(self, items: list[FeedItem]):
            self._items = items

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def scalars(self, _statement):
            return SimpleNamespace(all=lambda: list(self._items))

        def get(self, _model, item_id: int):
            return next((it for it in self._items if it.id == item_id), None)

        def commit(self):
            pass

    class FakeSessionMaker(sessionmaker):
        def __init__(self, items: list[FeedItem]):
            self._items = items

        def __call__(self, **kwargs):
            return FakeSession(self._items)

    ingested_by_item: dict[int, list[str]] = {}

    def fake_ingest_item_images(_session, *, feed_item_id: int, candidates, **_kwargs):
        ingested_by_item[feed_item_id] = [c.source_url for c in candidates]
        return []

    async def fake_comments(self, _article_id: str):
        return []

    monkeypatch.setattr(source_sync, "ingest_item_images", fake_ingest_item_images)
    monkeypatch.setattr(HabrClient, "get_article_comments", fake_comments)

    asyncio.run(
        source_sync._collect_media_and_comments_for_source(
            FakeSessionMaker(stored_items),
            source_id=10,
            source_type=SourceType.HABR,
        )
    )

    assert ingested_by_item == {
        1: ["https://habrastorage.org/cover-201.jpg"],
        2: [
            "https://habrastorage.org/body-202.png",
            "https://habrastorage.org/lazy-202.webp",
        ],
    }
    assert item_cover_only.last_comments_synced_at is not None
    assert item_body_images.last_comments_synced_at is not None
