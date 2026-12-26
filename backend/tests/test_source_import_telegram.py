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
from app.services.source_import.sessions import TG_HANDSHAKE_LOCK_PREFIX, TG_HANDSHAKE_PREFIX
from app.services.source_import.telegram_import import (
    TelegramImportAuthError,
    TelegramImportDisabledError,
    TelegramImportFloodWaitError,
    TelegramImportHandshakeError,
    _default_client_factory,
    cancel_telegram_import,
    is_telegram_user_import_configured,
    start_telegram_import,
    verify_telegram_code,
    verify_telegram_password,
)


class FakeAsyncRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def set(
        self, key: str, value: str, ex: int | None = None, nx: bool = False
    ) -> bool:
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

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
        log_out_always_fail: bool = False,
    ) -> None:
        self.session = _FakeSession()
        self.dialogs = dialogs or []
        self.sign_in_exc = sign_in_exc
        self.password_sign_in_exc = password_sign_in_exc
        self.iter_dialogs_exc = iter_dialogs_exc
        self.log_out_fail_once = log_out_fail_once
        self.log_out_always_fail = log_out_always_fail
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
        if self.log_out_always_fail:
            raise ConnectionError("persistent logout failure")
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
    assert res.session_logged_out is True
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
        assert res1.session_logged_out is None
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
        assert res2.session_logged_out is True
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


def test_telegram_import_sign_in_timeout_triggers_logout_and_handshake_delete(tg_env, monkeypatch):
    """Регрессия: при таймауте sign_in выполняется best-effort log_out и удаление handshake."""
    from app.services.source_import import telegram_import

    monkeypatch.setattr(telegram_import, "TG_IMPORT_AUTH_TIMEOUT_SECONDS", 0.05)
    redis, settings, secret = tg_env

    class _SlowSignInClient(FakeTelegramClient):
        def __init__(self) -> None:
            super().__init__()
            self.disconnect_calls = 0

        async def sign_in(self, **_kwargs):
            await asyncio.sleep(5)

        async def disconnect(self) -> None:
            self.disconnect_calls += 1
            await super().disconnect()

    start_client = FakeTelegramClient()
    slow_client = _SlowSignInClient()

    async def run():
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: start_client,
        )
        with pytest.raises(
            telegram_import.ImportSessionUnavailableError,
            match="не ответил вовремя",
        ):
            await verify_telegram_code(
                handshake_id=hid,
                phone="+79991234567",
                code="12345",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=lambda *_a: slow_client,
            )
        return hid

    hid = asyncio.run(run())
    assert slow_client.log_out_calls == 1
    assert slow_client.disconnect_calls == 1
    assert f"{TG_HANDSHAKE_PREFIX}{hid}" not in redis.store


def test_telegram_import_cancelled_error_shields_logout_and_handshake_delete(tg_env):
    """Регрессия: при CancelledError во время iter_dialogs shield завершает log_out и delete."""
    redis, settings, secret = tg_env
    entered_dialogs = asyncio.Event()
    logout_finished = asyncio.Event()

    class _CancelDuringDialogsClient(FakeTelegramClient):
        async def iter_dialogs(self):
            entered_dialogs.set()
            await asyncio.sleep(5)
            yield SimpleNamespace(entity=None)

        async def log_out(self) -> None:
            await asyncio.sleep(0.02)
            self.log_out_calls += 1
            logout_finished.set()

    start_client = FakeTelegramClient()
    cancel_client = _CancelDuringDialogsClient()

    async def run():
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: start_client,
        )
        task = asyncio.create_task(
            verify_telegram_code(
                handshake_id=hid,
                phone="+79991234567",
                code="12345",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=lambda *_a: cancel_client,
            )
        )
        await entered_dialogs.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return hid

    hid = asyncio.run(run())
    assert logout_finished.is_set()
    assert cancel_client.log_out_calls == 1
    assert cancel_client.disconnected is True
    assert f"{TG_HANDSHAKE_PREFIX}{hid}" not in redis.store


def test_telegram_import_caps_scanned_dialogs_at_limit(tg_env, monkeypatch):
    """Регрессия: iter_dialogs останавливается по верхнему лимиту просмотренных диалогов."""
    from app.services.source_import import telegram_import

    monkeypatch.setattr(telegram_import, "MAX_TELEGRAM_SCANNED_DIALOGS", 5)
    redis, settings, secret = tg_env
    dialogs = [TgUser(id=i, first_name=f"User{i}") for i in range(10)]
    fake_client = FakeTelegramClient(dialogs=dialogs)

    async def run():
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: fake_client,
        )
        return await verify_telegram_code(
            handshake_id=hid,
            phone="+79991234567",
            code="12345",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: fake_client,
        )

    res = asyncio.run(run())
    assert res.status == "completed"
    assert res.truncated is True
    assert res.skipped_non_channel_count == 5


def test_telegram_double_logout_failure_returns_session_logged_out_false(tg_env):
    """Регрессия HIGH #2: при двойном сбое log_out возвращается session_logged_out=False."""
    from app.services.source_import.service import handle_telegram_verify_code

    redis, settings, secret = tg_env
    dialogs = [_make_public_channel(1, "tech_news_ru", "Tech News")]
    fake_client = FakeTelegramClient(dialogs=dialogs, log_out_always_fail=True)
    factory = lambda *_args: fake_client  # noqa: E731
    fake_db = SimpleNamespace(execute=lambda *a, **kw: SimpleNamespace(all=lambda: []))

    async def run():
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=factory,
        )
        resp = await handle_telegram_verify_code(
            handshake_id=hid,
            phone="+79991234567",
            code="54321",
            user_id=10,
            session=fake_db,  # type: ignore[arg-type]
            secret=secret,
            settings=settings,
            client_factory=factory,
        )
        return hid, resp

    hid, resp = asyncio.run(run())
    assert resp.status == "completed"
    assert resp.channels_count == 1
    assert resp.import_session_id is not None
    assert resp.session_logged_out is False
    assert fake_client.log_out_calls == 2
    assert fake_client.disconnected is True
    assert f"{TG_HANDSHAKE_PREFIX}{hid}" not in redis.store


def test_telegram_concurrent_verify_code_and_password_rejected_by_lock(tg_env):
    """Регрессия HIGH #3: параллельный verify с тем же handshake_id отклоняется по lock."""
    redis, settings, secret = tg_env

    async def run_all():
        entered_sign_in = asyncio.Event()
        release_sign_in = asyncio.Event()
        sign_in_calls = 0

        class _BlockingSignInClient(FakeTelegramClient):
            async def sign_in(self, *, phone=None, code=None, phone_code_hash=None, password=None):
                nonlocal sign_in_calls
                sign_in_calls += 1
                entered_sign_in.set()
                await release_sign_in.wait()
                return await super().sign_in(
                    phone=phone, code=code, phone_code_hash=phone_code_hash, password=password
                )

        # Гонка двух verify_telegram_code
        start_client = FakeTelegramClient()
        hid = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: start_client,
        )
        blocking_client = _BlockingSignInClient(
            dialogs=[_make_public_channel(1, "tech_news_ru", "Tech News")]
        )
        first = asyncio.create_task(
            verify_telegram_code(
                handshake_id=hid,
                phone="+79991234567",
                code="12345",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=lambda *_a: blocking_client,
            )
        )
        await entered_sign_in.wait()
        with pytest.raises(TelegramImportHandshakeError, match="уже выполняется"):
            await verify_telegram_code(
                handshake_id=hid,
                phone="+79991234567",
                code="12345",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=lambda *_a: blocking_client,
            )
        release_sign_in.set()
        res = await first
        assert res.status == "completed"
        assert sign_in_calls == 1
        assert f"{TG_HANDSHAKE_LOCK_PREFIX}{hid}" not in redis.store

        # Гонка двух verify_telegram_password
        sign_in_calls = 0
        entered_sign_in.clear()
        release_sign_in.clear()
        hid2 = await start_telegram_import(
            phone="+79991234567",
            user_id=10,
            secret=secret,
            settings=settings,
            client_factory=lambda *_a: start_client,
        )
        blocking_pw_client = _BlockingSignInClient(
            dialogs=[_make_public_channel(2, "python_ru", "Python RU")]
        )
        first_pw = asyncio.create_task(
            verify_telegram_password(
                handshake_id=hid2,
                password="secret-2fa-password",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=lambda *_a: blocking_pw_client,
            )
        )
        await entered_sign_in.wait()
        with pytest.raises(TelegramImportHandshakeError, match="уже выполняется"):
            await verify_telegram_password(
                handshake_id=hid2,
                password="secret-2fa-password",
                user_id=10,
                secret=secret,
                settings=settings,
                client_factory=lambda *_a: blocking_pw_client,
            )
        release_sign_in.set()
        res_pw = await first_pw
        assert res_pw.status == "completed"
        assert sign_in_calls == 1
        assert f"{TG_HANDSHAKE_LOCK_PREFIX}{hid2}" not in redis.store

    asyncio.run(run_all())


def test_telegram_default_client_factory_sets_device_metadata(monkeypatch):
    """Регрессия MEDIUM #8: Telethon получает device_model/system_version/app_version."""
    import telethon

    captured: dict[str, object] = {}

    class _FakeTelethonClient:
        def __init__(self, session, api_id, api_hash, **kwargs):
            captured["session"] = session
            captured["api_id"] = api_id
            captured["api_hash"] = api_hash
            captured["kwargs"] = kwargs

    monkeypatch.setattr(telethon, "TelegramClient", _FakeTelethonClient)
    _default_client_factory(12345, "hash-abc", "")
    assert captured["api_id"] == 12345
    assert captured["api_hash"] == "hash-abc"
    assert captured["kwargs"] == {
        "device_model": "Upivo (temporary import)",
        "system_version": "Upivo Cloud",
        "app_version": "1.0",
    }


def test_telegram_user_import_enabled_default_true_and_explicit_false(tg_env):
    """Флаг telegram_user_import_enabled=True по умолчанию; при False импорт отключён."""
    from app.services.source_import.service import get_capabilities

    _redis, _settings, secret = tg_env

    default_settings = Settings(
        auth_token_secret=secret,
        telegram_api_id="12345",
        telegram_api_hash="api-hash-secret",
    )
    assert default_settings.telegram_user_import_enabled is True
    assert is_telegram_user_import_configured(default_settings) is True
    assert get_capabilities(default_settings).telegram_mtproto is True

    disabled_settings = Settings(
        auth_token_secret=secret,
        telegram_user_import_enabled=False,
        telegram_api_id="12345",
        telegram_api_hash="api-hash-secret",
    )
    assert is_telegram_user_import_configured(disabled_settings) is False
    assert get_capabilities(disabled_settings).telegram_mtproto is False
    with pytest.raises(TelegramImportDisabledError):
        asyncio.run(
            start_telegram_import(
                phone="+79991234567",
                user_id=10,
                secret=secret,
                settings=disabled_settings,
            )
        )
