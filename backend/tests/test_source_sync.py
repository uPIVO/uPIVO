"""Source selection uses SQL DISTINCT, independent of the number of subscribers."""

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.connectors.habr.client import HabrClient
from app.connectors.telegram.errors import TelegramNonChannelError
from app.models.enums import SourceType
from app.models.source import Source
from app.services import source_sync
from app.services.source_sync import SourceSyncResult


@pytest.mark.parametrize(
    ("links", "expected"),
    [
        ([(1, 10, True), (2, 10, True)], [10]),
        ([(1, 10, True), (1, 20, True)], [10, 20]),
        ([(1, 10, False)], []),
        ([(1, 10, True), (2, 10, False)], [10]),
    ],
)
def test_active_sources_sync_once_per_distinct_enabled_source(monkeypatch, links, expected):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sources (id INTEGER PRIMARY KEY)"))
        connection.execute(
            text("CREATE TABLE user_sources (user_id INTEGER, source_id INTEGER, enabled BOOLEAN)")
        )
        for source_id in {link[1] for link in links}:
            connection.execute(text("INSERT INTO sources (id) VALUES (:id)"), {"id": source_id})
        for user_id, source_id, enabled in links:
            connection.execute(
                text("INSERT INTO user_sources VALUES (:user_id, :source_id, :enabled)"),
                {"user_id": user_id, "source_id": source_id, "enabled": enabled},
            )

    calls = []

    async def fake_sync_source(source_id, *, session_factory, limit):
        calls.append(source_id)
        return SourceSyncResult(source_id, "youtube", "empty")

    monkeypatch.setattr(source_sync, "sync_source", fake_sync_source)
    results = asyncio.run(
        source_sync.sync_active_sources(session_factory=sessionmaker(bind=engine))
    )
    assert calls == expected
    assert [row.source_id for row in results] == expected
    engine.dispose()


def test_sync_sources_deduplicates_explicit_ids(monkeypatch):
    calls = []

    async def fake_sync_source(source_id, *, session_factory, limit):
        calls.append((source_id, session_factory, limit))
        return SourceSyncResult(source_id, "youtube", "empty")

    monkeypatch.setattr(source_sync, "sync_source", fake_sync_source)
    factory = object()
    results = asyncio.run(
        source_sync.sync_sources([20, 10, 20, 10], session_factory=factory, limit=3)
    )
    assert calls == [(10, factory, 3), (20, factory, 3)]
    assert [row.source_id for row in results] == [10, 20]


class _SourceSession:
    def __init__(self, source):
        self.source = source
        self.commits = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def get(self, _model, source_id):
        return self.source if self.source.id == source_id else None

    def commit(self):
        self.commits += 1


def test_sync_source_fetches_youtube_before_the_write_transaction(monkeypatch):
    source = SimpleNamespace(
        id=10,
        type=SourceType.YOUTUBE,
        canonical_url="https://youtube.test/channel",
        external_id="c",
    )
    sessions = []
    events = []
    fetch = SimpleNamespace(items=[object()])

    def factory():
        events.append("session")
        session = _SourceSession(source)
        sessions.append(session)
        return session

    class FakeConnector:
        def fetch(self, url, *, limit, session=None, session_factory=None):
            assert url == "https://youtube.test/channel"
            assert limit == 3
            # Пишущая сессия ещё не открыта: HTTP идёт вне транзакции.
            assert len(sessions) == 1
            assert session is None
            assert session_factory is factory
            events.append("fetch")
            return fetch

    def fake_persist(session, given_fetch, *, source):
        events.append("persist")
        assert given_fetch is fetch
        assert source is sessions[-1].source
        return SimpleNamespace(inserted=2, updated=1)

    monkeypatch.setattr(source_sync, "YouTubeConnector", FakeConnector)
    monkeypatch.setattr(source_sync, "persist_fetch", fake_persist)
    result = asyncio.run(source_sync.sync_source(10, session_factory=factory, limit=3))

    # Первая сессия — чтение каталога, вторая — короткая запись.
    assert events == ["session", "fetch", "session", "persist"]
    assert sessions[-1].commits == 1
    assert (result.fetched, result.saved, result.inserted, result.updated) == (1, 3, 2, 1)
    assert result.status == "collected"


def test_sync_source_delegates_to_reddit_service(monkeypatch):
    source = SimpleNamespace(
        id=20, type=SourceType.REDDIT, canonical_url="https://reddit.test/r/python",
        external_id="python",
    )
    calls = []

    def fake_reddit(factory, subreddit, *, limit):
        calls.append((factory, subreddit, limit))
        return SimpleNamespace(fetched=4, saved=2)

    monkeypatch.setattr(source_sync, "sync_reddit", fake_reddit)
    def factory():
        return _SourceSession(source)
    result = asyncio.run(source_sync.sync_source(20, session_factory=factory))
    assert calls == [(factory, "python", None)]
    assert (result.fetched, result.saved, result.status) == (4, 2, "collected")


def test_sync_source_delegates_to_habr_service(monkeypatch):
    source = SimpleNamespace(
        id=30, type=SourceType.HABR, canonical_url=HabrClient.RSS_URL,
        external_id="habr:articles",
    )
    sessions = []
    calls = []

    def factory():
        session = _SourceSession(source)
        sessions.append(session)
        return session

    class FakeHabrService:
        def __init__(self, session):
            calls.append(session)

        async def sync_publications(self, limit=None, *, source_id=None, rss_url=None):
            calls.append((limit, source_id, rss_url))
            return SimpleNamespace(fetched=5, saved=2)

    monkeypatch.setattr(source_sync, "HabrService", FakeHabrService)
    result = asyncio.run(source_sync.sync_source(30, session_factory=factory, limit=3))
    assert calls == [sessions[-1], (3, 30, HabrClient.RSS_URL)]
    assert result == SourceSyncResult(
        source_id=30, source_type="habr", status="collected",
        fetched=5, saved=2, inserted=2, updated=0,
    )


@pytest.mark.parametrize(
    ("ext_id", "rss_url"),
    [
        ("habr:hub:python", "https://habr.com/ru/rss/hubs/python/articles/"),
        ("habr:user:alice", "https://habr.com/ru/rss/users/alice/publications/articles/"),
        ("habr:company:yandex", "https://habr.com/ru/rss/companies/yandex/articles/"),
        ("habr:flow:develop", "https://habr.com/ru/rss/flows/develop/articles/"),
    ],
)
def test_sync_source_accepts_multifeed_habr_urls(monkeypatch, ext_id, rss_url):
    source = SimpleNamespace(
        id=31, type=SourceType.HABR, canonical_url=rss_url, external_id=ext_id,
    )
    calls = []

    def factory():
        return _SourceSession(source)

    class FakeHabrService:
        def __init__(self, _session):
            pass

        async def sync_publications(self, limit=None, *, source_id=None, rss_url=None):
            calls.append((limit, source_id, rss_url))
            return SimpleNamespace(fetched=3, saved=3)

    monkeypatch.setattr(source_sync, "HabrService", FakeHabrService)
    result = asyncio.run(source_sync.sync_source(31, session_factory=factory, limit=5))
    assert calls == [(5, 31, rss_url)]
    assert result.status == "collected"


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://habr.com/ru/news/",
        "https://habr.com/ru/articles/12345/",
        "https://evil.example/ru/rss/articles/",
    ],
)
def test_sync_source_skips_non_rss_habr_urls(monkeypatch, bad_url):
    source = SimpleNamespace(
        id=32, type=SourceType.HABR, canonical_url=bad_url, external_id="habr:articles",
    )

    def factory():
        return _SourceSession(source)

    class UnexpectedHabrService:
        def __init__(self, _session):
            raise AssertionError("HabrService must not be called for unsupported URL")

    monkeypatch.setattr(source_sync, "HabrService", UnexpectedHabrService)
    result = asyncio.run(source_sync.sync_source(32, session_factory=factory))
    assert result.status == "skipped"
    assert result.reason == "unsupported Habr URL"


def test_sync_source_delegates_to_telegram_service(monkeypatch):
    url = "https://t.me/example_channel"
    source = SimpleNamespace(
        id=40, type=SourceType.TELEGRAM, canonical_url=url, external_id="-10012345",
    )
    channel = object()
    calls = []

    def factory():
        return _SourceSession(source)

    class FakeTelegramConnector:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def resolve_channel(self, given_url):
            calls.append(("resolve", given_url))
            return channel

    async def fake_sync(given_channel, connector, given_factory, *, limit):
        calls.append(("sync", given_channel, connector, given_factory, limit))
        return 3, 99

    monkeypatch.setattr(source_sync, "TelegramConnector", FakeTelegramConnector)
    monkeypatch.setattr(source_sync, "map_channel", lambda _: {"external_id": "-10012345"})
    monkeypatch.setattr(source_sync, "sync_telegram_channel", fake_sync)
    result = asyncio.run(source_sync.sync_source(40, session_factory=factory, limit=7))
    assert calls[0] == ("resolve", url)
    assert calls[1][0] == "sync"
    assert calls[1][1] is channel
    assert isinstance(calls[1][2], FakeTelegramConnector)
    assert calls[1][3:] == (factory, 7)
    assert result == SourceSyncResult(
        source_id=40, source_type="telegram", status="collected", fetched=3, saved=3,
    )


def test_telegram_source_without_external_id_keeps_user_link_source(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE sources (id INTEGER PRIMARY KEY, type TEXT NOT NULL, "
                "name TEXT NOT NULL, canonical_url TEXT NOT NULL, external_id TEXT, "
                "last_synced_at DATETIME, created_at DATETIME)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(40, 'telegram', 'Pending channel', 'https://t.me/example_channel')"
            )
        )
    factory = sessionmaker(bind=engine)
    channel = object()

    class FakeTelegramConnector:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def resolve_channel(self, url):
            assert url == "https://t.me/example_channel"
            return channel

    async def fake_sync(given_channel, connector, given_factory, *, limit):
        assert given_channel is channel and given_factory is factory and limit is None
        with factory() as session:
            assert session.get(Source, 40).external_id == "-10012345"
        return 2, 7

    monkeypatch.setattr(source_sync, "TelegramConnector", FakeTelegramConnector)
    monkeypatch.setattr(
        source_sync,
        "map_channel",
        lambda _: {
            "external_id": "-10012345",
            "canonical_url": "https://t.me/example_channel",
            "name": "Example channel",
        },
    )
    monkeypatch.setattr(source_sync, "sync_telegram_channel", fake_sync)

    result = asyncio.run(source_sync.sync_source(40, session_factory=factory))
    assert result.status == "collected" and result.source_id == 40
    with factory() as session:
        source = session.get(Source, 40)
        assert source.external_id == "-10012345" and source.name == "Example channel"
    engine.dispose()


@pytest.mark.parametrize(
    ("limit", "expected_batch_limit"),
    [
        (2, 2),
        (None, source_sync.DEFAULT_MEDIA_COMMENTS_BATCH_LIMIT),
    ],
)
@pytest.mark.parametrize(
    "source_type",
    [SourceType.YOUTUBE, SourceType.HABR, SourceType.REDDIT, SourceType.TELEGRAM],
)
def test_sync_source_propagates_limit_to_media_and_comments_batch(
    monkeypatch, source_type, limit, expected_batch_limit
):
    urls = {
        SourceType.YOUTUBE: ("https://youtube.test/channel", "chan"),
        SourceType.HABR: (HabrClient.RSS_URL, "habr:articles"),
        SourceType.REDDIT: ("https://reddit.test/r/python", "python"),
        SourceType.TELEGRAM: ("https://t.me/example_channel", "-10012345"),
    }
    url, ext_id = urls[source_type]
    source = SimpleNamespace(
        id=55,
        type=source_type,
        canonical_url=url,
        external_id=ext_id,
    )

    def factory():
        return _SourceSession(source)

    recorded_batch_limits: list[int] = []

    async def fake_collect_media_and_comments(
        _factory,
        *,
        source_id,
        source_type,
        telegram_connector=None,
        telegram_channel=None,
        batch_limit=source_sync.DEFAULT_MEDIA_COMMENTS_BATCH_LIMIT,
    ):
        assert source_id == 55
        recorded_batch_limits.append(batch_limit)

    monkeypatch.setattr(
        source_sync, "_collect_media_and_comments_for_source", fake_collect_media_and_comments
    )

    if source_type is SourceType.YOUTUBE:
        class FakeYouTube:
            def fetch(self, _url, *, limit, session_factory=None):
                return SimpleNamespace(items=[object()])

        monkeypatch.setattr(source_sync, "YouTubeConnector", FakeYouTube)
        monkeypatch.setattr(
            source_sync,
            "persist_fetch",
            lambda _s, _f, *, source: SimpleNamespace(inserted=1, updated=0),
        )
    elif source_type is SourceType.HABR:
        class FakeHabr:
            def __init__(self, _session):
                pass

            async def sync_publications(self, limit=None, *, source_id=None, rss_url=None):
                return SimpleNamespace(fetched=1, saved=1)

        monkeypatch.setattr(source_sync, "HabrService", FakeHabr)
    elif source_type is SourceType.REDDIT:
        monkeypatch.setattr(
            source_sync,
            "sync_reddit",
            lambda _f, _sub, *, limit: SimpleNamespace(fetched=1, saved=1),
        )
    elif source_type is SourceType.TELEGRAM:
        class FakeTelegram:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def resolve_channel(self, _url):
                return object()

        async def fake_tg_sync(_ch, _conn, _factory, *, limit):
            return 1, 10

        monkeypatch.setattr(source_sync, "TelegramConnector", FakeTelegram)
        monkeypatch.setattr(source_sync, "map_channel", lambda _: {"external_id": "-10012345"})
        monkeypatch.setattr(source_sync, "sync_telegram_channel", fake_tg_sync)

    result = asyncio.run(source_sync.sync_source(55, session_factory=factory, limit=limit))
    assert result.status == "collected"
    assert recorded_batch_limits == [expected_batch_limit]


def test_collect_media_skips_textless_telegram_items():
    items = [
        SimpleNamespace(
            id=1,
            external_id="message:101",
            body_text="Есть подпись",
            raw_payload={"message_ids": [101], "ai_eligible": True},
            last_comments_synced_at=None,
        ),
        SimpleNamespace(
            id=2,
            external_id="message:102",
            body_text="   ",
            raw_payload={"message_ids": [102], "ai_eligible": False},
            last_comments_synced_at=None,
        ),
    ]

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def scalars(self, _statement):
            # Имитируем WHERE last_comments_synced_at IS NULL ORDER BY id DESC LIMIT 1.
            pending = sorted(
                (it for it in items if it.last_comments_synced_at is None),
                key=lambda it: it.id,
                reverse=True,
            )[:1]
            return SimpleNamespace(all=lambda: pending)

        def get(self, _model, item_id):
            return next((it for it in items if it.id == item_id), None)

        def commit(self):
            pass

    class FakeFactory(source_sync.sessionmaker):
        def __call__(self, **_kwargs):
            return FakeSession()

    downloaded: list[list[int]] = []
    comments_fetched: list[int] = []

    class FakeTelegramConnector:
        async def download_post_photos(self, _channel, msg_ids):
            downloaded.append(msg_ids)
            return []

        async def fetch_post_comments(self, _channel, msg_id):
            comments_fetched.append(msg_id)
            return []

    # Первый запуск забирает свежий textless-пост (id=2): не скачивает медиа, но помечает его.
    asyncio.run(
        source_sync._collect_media_and_comments_for_source(
            FakeFactory(),
            source_id=77,
            source_type=SourceType.TELEGRAM,
            telegram_connector=FakeTelegramConnector(),
            telegram_channel=object(),
            batch_limit=1,
        )
    )
    assert downloaded == []
    assert comments_fetched == []
    assert items[1].last_comments_synced_at is not None

    # Второй запуск не застревает на textless-посте и обрабатывает старый пост с текстом (id=1).
    asyncio.run(
        source_sync._collect_media_and_comments_for_source(
            FakeFactory(),
            source_id=77,
            source_type=SourceType.TELEGRAM,
            telegram_connector=FakeTelegramConnector(),
            telegram_channel=object(),
            batch_limit=1,
        )
    )
    assert downloaded == [[101]]
    assert comments_fetched == [101]
    assert items[0].last_comments_synced_at is not None


def _create_sources_health_db(*, sync_status: str = "active", last_error: str | None = None):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE sources (id INTEGER PRIMARY KEY, type TEXT NOT NULL, "
                "name TEXT NOT NULL, canonical_url TEXT NOT NULL, external_id TEXT, "
                "sync_status TEXT NOT NULL, last_error TEXT, "
                "last_synced_at DATETIME, created_at DATETIME)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url, external_id, "
                "sync_status, last_error) VALUES "
                "(90, 'telegram', 'Target', 'https://t.me/not_a_channel', "
                "'not_a_channel', :sync_status, :last_error)"
            ),
            {"sync_status": sync_status, "last_error": last_error},
        )
    return engine


def test_sync_source_marks_non_channel_telegram_error_fail_fast(monkeypatch):
    engine = _create_sources_health_db()
    factory = sessionmaker(bind=engine)
    sync_called = False

    class FakeTelegramConnector:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def resolve_channel(self, _url):
            raise TelegramNonChannelError(
                "The resolved Telegram target is not a broadcast channel."
            )

    async def unexpected_sync(*_args, **_kwargs):
        nonlocal sync_called
        sync_called = True
        return 1, 1

    monkeypatch.setattr(source_sync, "TelegramConnector", FakeTelegramConnector)
    monkeypatch.setattr(source_sync, "sync_telegram_channel", unexpected_sync)

    result = asyncio.run(source_sync.sync_source(90, session_factory=factory))

    assert result == SourceSyncResult(90, "telegram", "failed", reason="non_channel")
    assert sync_called is False
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT sync_status, last_error FROM sources WHERE id = 90")
        ).one()
    assert row.sync_status == "error"
    assert row.last_error == source_sync._NON_CHANNEL_ERROR_MESSAGE
    engine.dispose()


def test_sync_source_records_generic_error_and_resets_health_on_success(monkeypatch):
    engine = _create_sources_health_db()
    factory = sessionmaker(bind=engine)

    class FailingTelegramConnector:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def resolve_channel(self, _url):
            raise RuntimeError("secret-internal-detail")

    monkeypatch.setattr(source_sync, "TelegramConnector", FailingTelegramConnector)
    failed = asyncio.run(source_sync.sync_source(90, session_factory=factory))
    assert failed == SourceSyncResult(90, "telegram", "failed", reason="RuntimeError")
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT sync_status, last_error FROM sources WHERE id = 90")
        ).one()
    assert row.sync_status == "error"
    assert row.last_error == "RuntimeError"

    class OkTelegramConnector:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def resolve_channel(self, _url):
            return object()

    async def fake_sync(_channel, _connector, _factory, *, limit):
        return 1, 5

    monkeypatch.setattr(source_sync, "TelegramConnector", OkTelegramConnector)
    monkeypatch.setattr(source_sync, "map_channel", lambda _: {"external_id": "not_a_channel"})
    monkeypatch.setattr(source_sync, "sync_telegram_channel", fake_sync)
    monkeypatch.setattr(
        source_sync, "_collect_media_and_comments_for_source", lambda *_a, **_kw: asyncio.sleep(0)
    )

    recovered = asyncio.run(source_sync.sync_source(90, session_factory=factory))
    assert recovered.status == "collected"
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT sync_status, last_error FROM sources WHERE id = 90")
        ).one()
    assert row.sync_status == "active"
    assert row.last_error is None
    engine.dispose()
