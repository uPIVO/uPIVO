"""Тесты одноразового MTProto-импорта каналов Telegram (013) с моками Telethon."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest
from telethon.tl.types import Channel, Chat
from telethon.tl.types import User as TgUser

from app.core.config import Settings
from app.core.redis import set_async_redis_client_override
from app.services.source_import.sessions import TG_HANDSHAKE_PREFIX
from app.services.source_import.telegram_import import (
    TelegramImportAuthError,
    TelegramImportFloodWaitError,
    TelegramImportHandshakeError,
    cancel_telegram_import,
    start_telegram_import,
    verify_telegram_code,
    verify_telegram_password,
)


class FakeAsyncRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key] = value

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


class SessionPasswordNeededError(Exception):
    pass


class PhoneCodeInvalidError(Exception):
    pass


class FloodWaitError(Exception):
    def __init__(self, seconds: int) -> None:
        self.seconds = seconds
        super().__init__(f"FloodWait {seconds}")


class _FakeSession:
    def __init__(self, value: str = "FAKE_SESSION_TOKEN") -> None:
        self._value = value

    def save(self) -> str:
        return self._value


class FakeTelegramClient:
    def __init__(
        self,
        *,
        dialogs: list | None = None,
        sign_in_exc: Exception | None = None,
        password_sign_in_exc: Exception | None = None,
        iter_dialogs_exc: Exception | None = None,
        log_out_fail_once: bool = False,
    ) -> None:
        self.session = _FakeSession()
        self.dialogs = dialogs or []
        self.sign_in_exc = sign_in_exc
        self.password_sign_in_exc = password_sign_in_exc
        self.iter_dialogs_exc = iter_dialogs_exc
        self.log_out_fail_once = log_out_fail_once
        self.connected = False
        self.disconnected = False
        self.log_out_calls = 0

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.disconnected = True

    async def send_code_request(self, phone: str):
        return SimpleNamespace(phone_code_hash="pch-123")

    async def sign_in(self, *, phone=None, code=None, phone_code_hash=None, password=None):
        if password is not None:
            if self.password_sign_in_exc:
                raise self.password_sign_in_exc
            return None
        if self.sign_in_exc:
            raise self.sign_in_exc
        return None

    async def iter_dialogs(self):
        if self.iter_dialogs_exc:
            raise self.iter_dialogs_exc
        for entity in self.dialogs:
            yield SimpleNamespace(entity=entity)

    async def log_out(self) -> None:
        self.log_out_calls += 1
        if self.log_out_fail_once and self.log_out_calls == 1:
            raise ConnectionError("transient glitch")

    async def __call__(self, request):
        return SimpleNamespace(hint="my-2fa-hint")


def _make_public_channel(channel_id: int, username: str, title: str):
    return Channel(
        id=channel_id,
        title=title,
        photo=None,
        date=None,
        username=username,
        broadcast=True,
        access_hash=1,
    )


def _make_private_channel(channel_id: int, title: str):
    return Channel(
        id=channel_id,
        title=title,
        photo=None,
        date=None,
        username=None,
        broadcast=True,
        access_hash=2,
    )


def _make_megagroup(channel_id: int, username: str, title: str):
    return Channel(
        id=channel_id,
        title=title,
        photo=None,
        date=None,
        username=username,
        broadcast=False,
        megagroup=True,
        access_hash=3,
    )


@pytest.fixture
def tg_env():
    redis = FakeAsyncRedis()
    set_async_redis_client_override(redis)
    settings = Settings(
        auth_token_secret="test-secret-013-minimum-32-characters-long",
        telegram_user_import_enabled=True,
        telegram_api_id="12345",
        telegram_api_hash="api-hash-secret",
    )
    yield redis, settings, settings.auth_token_secret.get_secret_value()
    set_async_redis_client_override(None)


def test_telegram_import_filters_non_channels_and_logs_out(tg_env, caplog):
    caplog.set_level(logging.DEBUG)
    redis, settings, secret = tg_env
    dialogs = [
        _make_public_channel(1, "tech_news_ru", "Tech News"),
        _make_private_channel(2, "Private Channel"),
        _make_megagroup(3, "some_group", "Chat Group"),
        Chat(id=4, title="Basic Chat", photo=None, participants_count=5, date=None, version=1),
        TgUser(id=5, first_name="Alice"),
    ]
    fake_client = FakeTelegramClient(dialogs=dialogs, log_out_fail_once=True)
    factory = lambda *_args: fake_client  # noqa: E731

    async def run():
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=factory,
        )
        assert f"{TG_HANDSHAKE_PREFIX}{hid}" in redis.store
        assert "+79991234567" not in redis.store[f"{TG_HANDSHAKE_PREFIX}{hid}"]

        res = await verify_telegram_code(
            handshake_id=hid,
            phone="+79991234567",
            code="54321",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=factory,
        )
        return hid, res

    hid, res = asyncio.run(run())
    assert res.status == "completed"
    assert res.items is not None and len(res.items) == 1
    assert res.items[0].external_id == "tech_news_ru"
    assert res.skipped_non_channel_count == 4
    # log_out должен быть вызван (с 1 retry при временной ошибке)
    assert fake_client.log_out_calls == 2
    assert fake_client.disconnected is True
    # Handshake удалён из Redis
    assert f"{TG_HANDSHAKE_PREFIX}{hid}" not in redis.store
    # Никаких PII/секретов в логах
    assert "+79991234567" not in caplog.text
    assert "54321" not in caplog.text
    assert "FAKE_SESSION_TOKEN" not in caplog.text


def test_telegram_logout_and_cleanup_on_iter_dialogs_error(tg_env):
    redis, settings, secret = tg_env
    fake_client = FakeTelegramClient(iter_dialogs_exc=RuntimeError("boom"))
    factory = lambda *_args: fake_client  # noqa: E731

    async def run():
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=factory,
        )
        with pytest.raises(RuntimeError, match="boom"):
            await verify_telegram_code(
                handshake_id=hid,
                phone="+79991234567",
                code="12345",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=factory,
            )
        return hid

    hid = asyncio.run(run())
    assert fake_client.log_out_calls == 1
    assert fake_client.disconnected is True
    assert f"{TG_HANDSHAKE_PREFIX}{hid}" not in redis.store


def test_telegram_2fa_flow_and_cancel(tg_env):
    redis, settings, secret = tg_env
    step1_client = FakeTelegramClient(sign_in_exc=SessionPasswordNeededError())
    step2_client = FakeTelegramClient(dialogs=[_make_public_channel(10, "python_ru", "Python RU")])

    async def run():
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: step1_client,
        )
        res1 = await verify_telegram_code(
            handshake_id=hid,
            phone="+79991234567",
            code="12345",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: step1_client,
        )
        assert res1.status == "password_required"
        assert res1.password_hint == "my-2fa-hint"
        assert step1_client.log_out_calls == 0

        res2 = await verify_telegram_password(
            handshake_id=hid,
            password="my-2fa-password",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: step2_client,
        )
        assert res2.status == "completed"
        assert res2.items is not None and len(res2.items) == 1
        assert step2_client.log_out_calls == 1
        assert f"{TG_HANDSHAKE_PREFIX}{hid}" not in redis.store
        assert f"upivo:tg_handshake_attempts:{hid}" not in redis.store
        assert f"upivo:tg_handshake_pw_attempts:{hid}" not in redis.store

        # Cancel deletes handshake
        hid2 = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: step1_client,
        )
        await cancel_telegram_import(handshake_id=hid2, user_id=10, secret=secret)
        assert f"{TG_HANDSHAKE_PREFIX}{hid2}" not in redis.store

    asyncio.run(run())


def test_telegram_max_3_attempts_and_flood_wait(tg_env):
    redis, settings, secret = tg_env
    invalid_client = FakeTelegramClient(sign_in_exc=PhoneCodeInvalidError())
    flood_client = FakeTelegramClient(sign_in_exc=FloodWaitError(125))

    async def run():
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: invalid_client,
        )
        for _ in range(2):
            with pytest.raises(TelegramImportAuthError, match="Неверный код подтверждения"):
                await verify_telegram_code(
                    handshake_id=hid,
                    phone="+79991234567",
                    code="00000",
                    user_id=10,
                    secret=secret,
                    settings=settings,
                    client_factory=lambda *_a: invalid_client,
                )
        with pytest.raises(TelegramImportHandshakeError, match="Превышено количество попыток"):
            await verify_telegram_code(
                handshake_id=hid,
                phone="+79991234567",
                code="00000",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=lambda *_a: invalid_client,
            )
        assert f"{TG_HANDSHAKE_PREFIX}{hid}" not in redis.store
        assert f"upivo:tg_handshake_attempts:{hid}" not in redis.store
        assert f"upivo:tg_handshake_pw_attempts:{hid}" not in redis.store

        hid_f = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: flood_client,
        )
        with pytest.raises(TelegramImportFloodWaitError) as exc_info:
            await verify_telegram_code(
                handshake_id=hid_f,
                phone="+79991234567",
                code="12345",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=lambda *_a: flood_client,
            )
        assert "3 мин" in str(exc_info.value)
        assert f"{TG_HANDSHAKE_PREFIX}{hid_f}" not in redis.store

    asyncio.run(run())
