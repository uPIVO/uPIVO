"""Тесты TelegramDiscoveryProvider: изоляция сессии, фильтр каналов, addlist и FloodWait."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from telethon.tl.types import Channel, Chat, User

from app.core.config import Settings
from app.services.source_discovery import telegram_provider
from app.services.source_discovery.telegram_provider import (
    MSG_TELEGRAM_FLOOD_WAIT,
    InvalidTelegramFolderUrlError,
    TelegramDiscoveryFloodWaitError,
    TelegramDiscoveryProvider,
    TelegramDiscoveryUnavailableError,
    is_public_broadcast_channel,
    parse_telegram_folder_slug,
)


def _make_channel(
    cid: int,
    title: str,
    username: str | None,
    *,
    broadcast: bool = True,
    megagroup: bool = False,
    participants_count: int = 1000,
) -> Channel:
    return Channel(
        id=cid,
        title=title,
        photo=None,
        date=None,
        broadcast=broadcast,
        megagroup=megagroup,
        username=username,
        participants_count=participants_count,
    )


def _make_user(uid: int, username: str, *, bot: bool = False) -> User:
    return User(id=uid, first_name="Test", username=username, bot=bot)


def _make_chat(cid: int, title: str) -> Chat:
    return Chat(
        id=cid,
        title=title,
        photo=None,
        participants_count=10,
        date=None,
        version=1,
    )


class _FakeFloodWaitError(Exception):
    def __init__(self, seconds: int = 42) -> None:
        super().__init__(f"Flood wait {seconds}")
        self.seconds = seconds


_FakeFloodWaitError.__name__ = "FloodWaitError"


class _FakeClient:
    def __init__(self, response=None, exc: Exception | None = None) -> None:
        self._response = response
        self._exc = exc
        self.connected = False
        self.disconnected = False

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.disconnected = True

    async def __call__(self, _request):
        if self._exc is not None:
            raise self._exc
        return self._response


def test_parse_telegram_folder_slug_validation() -> None:
    assert parse_telegram_folder_slug("https://t.me/addlist/abc123_XYZ") == "abc123_XYZ"
    assert parse_telegram_folder_slug("telegram.me/addlist/tech-pack") == "tech-pack"
    for bad in (
        "https://t.me/durov",
        "https://t.me/+invitehash",
        "https://evil.example/addlist/abc123",
        "javascript:alert(1)",
        "https://t.me/addlist/a",
        "https://t.me/addlist/abc/extra",
    ):
        with pytest.raises(InvalidTelegramFolderUrlError):
            parse_telegram_folder_slug(bad)


def test_is_public_broadcast_channel_strict_filter() -> None:
    assert is_public_broadcast_channel(_make_channel(1, "Good", "valid_chan", broadcast=True))
    assert not is_public_broadcast_channel(
        _make_channel(2, "Group", "valid_group", broadcast=False, megagroup=True)
    )
    assert not is_public_broadcast_channel(_make_channel(3, "Private", None, broadcast=True))
    assert not is_public_broadcast_channel(_make_user(4, "some_user"))
    assert not is_public_broadcast_channel(_make_user(5, "some_bot", bot=True))
    assert not is_public_broadcast_channel(_make_chat(6, "Legacy group"))


def test_provider_never_uses_celery_telegram_session(monkeypatch) -> None:
    monkeypatch.setattr(telegram_provider, "cache_get_json", lambda _k: None)
    settings = Settings(
        telegram_api_id="12345",
        telegram_api_hash=SecretStr("abcdef"),
        telegram_session=SecretStr("CELERY_SESSION_MUST_NOT_BE_USED"),
        telegram_discovery_session=SecretStr(""),
    )
    provider = TelegramDiscoveryProvider(settings=settings)
    search_res = asyncio.run(provider.search("habr"))
    assert search_res.degraded is True
    assert any(item.external_id == "habr_com" for item in search_res.items)

    with pytest.raises(TelegramDiscoveryUnavailableError):
        asyncio.run(provider.import_telegram_folder("https://t.me/addlist/validSlug123"))


def test_folder_import_filters_non_channels_and_counts_skipped(monkeypatch) -> None:
    monkeypatch.setattr(telegram_provider, "cache_get_json", lambda _k: None)
    monkeypatch.setattr(telegram_provider, "cache_set_json", lambda *_a, **_kw: None)

    invite = SimpleNamespace(
        title=SimpleNamespace(text="Tech Pack"),
        chats=[
            _make_channel(1, "Good One", "good_one", broadcast=True, participants_count=5000),
            _make_channel(2, "Megagroup", "mega_chat", broadcast=False, megagroup=True),
            _make_channel(3, "No Username", None, broadcast=True),
            _make_chat(4, "Small Group"),
        ],
        users=[_make_user(10, "helper_bot", bot=True)],
    )
    used_sessions: list[str] = []

    def factory(_api_id, _api_hash, session_str):
        used_sessions.append(session_str)
        return _FakeClient(response=invite)

    settings = Settings(
        telegram_api_id="12345",
        telegram_api_hash=SecretStr("abcdef"),
        telegram_session=SecretStr("CELERY_SESSION"),
        telegram_discovery_session=SecretStr("DISCOVERY_SESSION"),
    )
    provider = TelegramDiscoveryProvider(settings=settings, client_factory=factory)
    result = asyncio.run(provider.import_telegram_folder("https://t.me/addlist/techpack"))

    assert used_sessions == ["DISCOVERY_SESSION"]
    assert result.folder_title == "Tech Pack"
    assert [c.external_id for c in result.items] == ["good_one"]
    # 1 megagroup + 1 private channel + 1 legacy chat + 1 bot user = 4
    assert result.skipped_non_channel_count == 4


def test_folder_import_flood_wait_error(monkeypatch) -> None:
    monkeypatch.setattr(telegram_provider, "cache_get_json", lambda _k: None)
    settings = Settings(
        telegram_api_id="12345",
        telegram_api_hash=SecretStr("abcdef"),
        telegram_discovery_session=SecretStr("DISCOVERY_SESSION"),
    )
    provider = TelegramDiscoveryProvider(
        settings=settings,
        client_factory=lambda *_: _FakeClient(exc=_FakeFloodWaitError(60)),
    )
    with pytest.raises(TelegramDiscoveryFloodWaitError, match=MSG_TELEGRAM_FLOOD_WAIT):
        asyncio.run(provider.import_telegram_folder("https://t.me/addlist/techpack"))


def test_telegram_flood_wait_circuit_breaker_blocks_without_connecting(monkeypatch) -> None:
    """Регрессия: после FloodWaitError circuit-breaker блокирует запросы без коннекта."""
    cache_store: dict[str, tuple[dict, int]] = {}
    monkeypatch.setattr(
        telegram_provider,
        "cache_get_json",
        lambda key: cache_store[key][0] if key in cache_store else None,
    )
    monkeypatch.setattr(
        telegram_provider,
        "cache_set_json",
        lambda key, val, *, ttl_seconds: cache_store.__setitem__(key, (val, ttl_seconds)),
    )

    connect_calls = 0

    def factory(*_args):
        nonlocal connect_calls
        connect_calls += 1
        return _FakeClient(exc=_FakeFloodWaitError(45))

    settings = Settings(
        telegram_api_id="12345",
        telegram_api_hash=SecretStr("abcdef"),
        telegram_discovery_session=SecretStr("DISCOVERY_SESSION"),
    )
    provider = TelegramDiscoveryProvider(settings=settings, client_factory=factory)

    with pytest.raises(TelegramDiscoveryFloodWaitError):
        asyncio.run(provider.import_telegram_folder("https://t.me/addlist/techpack"))
    assert connect_calls == 1
    assert telegram_provider.TG_FLOOD_WAIT_CACHE_KEY in cache_store
    assert cache_store[telegram_provider.TG_FLOOD_WAIT_CACHE_KEY][1] == 45

    # Повторный import_telegram_folder не создаёт клиента и не коннектится
    with pytest.raises(TelegramDiscoveryFloodWaitError):
        asyncio.run(provider.import_telegram_folder("https://t.me/addlist/otherpack"))
    assert connect_calls == 1

    # Поиск также возвращает degraded каталог без обращения к Telegram
    res = asyncio.run(provider.search("habr"))
    assert res.degraded is True
    assert res.message == MSG_TELEGRAM_FLOOD_WAIT
    assert connect_calls == 1


def test_telegram_discovery_timeout_releases_lock_and_degrades(monkeypatch) -> None:
    """Регрессия: таймаут connect/request вызывает disconnect, освобождает lock и деградирует."""
    from app.core.rate_limit import RateLimitResult

    monkeypatch.setattr(telegram_provider, "cache_get_json", lambda _k: None)
    monkeypatch.setattr(telegram_provider, "cache_set_json", lambda *_a, **_kw: None)
    monkeypatch.setattr(telegram_provider, "TG_DISCOVERY_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(
        telegram_provider,
        "check_rate_limit",
        lambda *_a, **_kw: RateLimitResult(allowed=True, retry_after_seconds=0, count=1),
    )

    class _HangingClient:
        def __init__(self, *, hang_on_connect: bool) -> None:
            self.hang_on_connect = hang_on_connect
            self.disconnected = False

        async def connect(self) -> None:
            if self.hang_on_connect:
                await asyncio.sleep(5)

        async def disconnect(self) -> None:
            self.disconnected = True

        async def __call__(self, _req):
            await asyncio.sleep(5)

    settings = Settings(
        telegram_api_id="12345",
        telegram_api_hash=SecretStr("abcdef"),
        telegram_discovery_session=SecretStr("DISCOVERY_SESSION"),
    )

    c1 = _HangingClient(hang_on_connect=True)
    provider1 = TelegramDiscoveryProvider(settings=settings, client_factory=lambda *_: c1)
    search_res = asyncio.run(provider1.search("habr"))
    assert search_res.degraded is True
    assert c1.disconnected is True
    assert not telegram_provider._DISCOVERY_LOCK.locked()

    c2 = _HangingClient(hang_on_connect=False)
    provider2 = TelegramDiscoveryProvider(settings=settings, client_factory=lambda *_: c2)
    with pytest.raises(TelegramDiscoveryUnavailableError):
        asyncio.run(provider2.import_telegram_folder("https://t.me/addlist/hangpack"))
    assert c2.disconnected is True
    assert not telegram_provider._DISCOVERY_LOCK.locked()


def test_telegram_live_search_global_rate_limit_degrades(monkeypatch) -> None:
    """Регрессия: превышение глобального rate limit на live SearchRequest не коннектится."""
    from app.core.rate_limit import RateLimitResult

    monkeypatch.setattr(telegram_provider, "cache_get_json", lambda _k: None)
    monkeypatch.setattr(telegram_provider, "cache_set_json", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        telegram_provider,
        "check_rate_limit",
        lambda *_a, **_kw: RateLimitResult(allowed=False, retry_after_seconds=30, count=16),
    )

    called = False

    def factory(*_args):
        nonlocal called
        called = True
        return _FakeClient()

    settings = Settings(
        telegram_api_id="12345",
        telegram_api_hash=SecretStr("abcdef"),
        telegram_discovery_session=SecretStr("DISCOVERY_SESSION"),
    )
    provider = TelegramDiscoveryProvider(settings=settings, client_factory=factory)
    res = asyncio.run(provider.search("habr"))
    assert res.degraded is True
    assert res.message == MSG_TELEGRAM_FLOOD_WAIT
    assert called is False
