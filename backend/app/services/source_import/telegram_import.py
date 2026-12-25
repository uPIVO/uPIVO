"""Одноразовый эфемерный MTProto-импорт публичных каналов Telegram (013)."""

from __future__ import annotations

import hmac
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.services.source_discovery.catalog import RawCatalogEntry
from app.services.source_discovery.telegram_provider import (
    _entity_to_entry,
    is_public_broadcast_channel,
)
from app.services.source_import.crypto import hash_phone, normalize_phone
from app.services.source_import.sessions import (
    TG_MAX_ATTEMPTS,
    delete_tg_handshake,
    increment_tg_handshake_attempts,
    load_tg_handshake,
    save_tg_handshake,
)

logger = logging.getLogger(__name__)

MAX_TELEGRAM_IMPORT_CHANNELS = 200

MSG_TG_DISABLED = "Импорт подписок из аккаунта Telegram временно отключён."
MSG_TG_HANDSHAKE_EXPIRED = "Срок действия кода истёк, запросите новый"
MSG_TG_INVALID_CODE = "Неверный код подтверждения"
MSG_TG_INVALID_PASSWORD = "Неверный облачный пароль Telegram"
MSG_TG_MAX_ATTEMPTS = "Превышено количество попыток. Запросите новый код подтверждения."
MSG_TG_PHONE_MISMATCH = "Номер телефона не совпадает с запрошенным кодом подтверждения."


class TelegramImportDisabledError(RuntimeError):
    """Одноразовый импорт Telegram выключен или не настроены API-ключи."""


class TelegramImportHandshakeError(ValueError):
    """Ошибка handshake (истёк, не найден, превышены попытки, несовпадение телефона)."""


class TelegramImportAuthError(ValueError):
    """Неверный код подтверждения или облачный пароль Telegram."""


class TelegramImportFloodWaitError(RuntimeError):
    """Ограничение Telegram FloodWaitError."""

    def __init__(self, seconds: int) -> None:
        self.retry_after_seconds = max(1, int(seconds))
        minutes = max(1, math.ceil(self.retry_after_seconds / 60))
        super().__init__(
            f"Telegram временно ограничил попытки входа. "
            f"Попробуйте через {minutes} мин или импортируйте папку."
        )


@dataclass(frozen=True, slots=True)
class TelegramImportResult:
    """Результат успешной авторизации и чтения публичных каналов."""

    status: str  # "completed" | "password_required"
    items: list[RawCatalogEntry] | None = None
    skipped_non_channel_count: int = 0
    truncated: bool = False
    password_hint: str | None = None


def is_telegram_user_import_configured(settings: Settings | None = None) -> bool:
    conf = settings or get_settings()
    if not conf.telegram_user_import_enabled:
        return False
    api_id_raw = conf.telegram_api_id.strip()
    api_hash = conf.telegram_api_hash.get_secret_value().strip()
    try:
        api_id = int(api_id_raw)
    except ValueError:
        return False
    return api_id > 0 and bool(api_hash)


def _get_telegram_api_creds(settings: Settings | None = None) -> tuple[int, str]:
    conf = settings or get_settings()
    if not is_telegram_user_import_configured(conf):
        raise TelegramImportDisabledError(MSG_TG_DISABLED)
    return int(conf.telegram_api_id.strip()), conf.telegram_api_hash.get_secret_value().strip()


def _default_client_factory(api_id: int, api_hash: str, session_str: str) -> Any:
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    return TelegramClient(StringSession(session_str), api_id, api_hash)


def _exc_name(exc: BaseException) -> str:
    return type(exc).__name__


def _flood_seconds(exc: BaseException) -> int:
    raw = getattr(exc, "seconds", 60)
    try:
        return max(1, int(raw))
    except (ValueError, TypeError):
        return 60


async def _safe_logout_and_disconnect(client: Any) -> None:
    """Гарантированно завершает временную сессию Telegram (1 retry при сетевом сбое)."""
    try:
        logged_out = False
        for attempt in range(2):
            try:
                await client.log_out()
                logged_out = True
                break
            except Exception as exc:
                if attempt == 0:
                    logger.warning(
                        "Повтор попытки log_out временной Telegram-сессии после %s",
                        _exc_name(exc),
                    )
                else:
                    logger.warning(
                        "Не удалось выполнить log_out временной Telegram-сессии после повтора: %s",
                        _exc_name(exc),
                    )
        if not logged_out:
            try:
                await client.disconnect()
            except Exception:
                pass
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def _safe_disconnect(client: Any) -> None:
    try:
        await client.disconnect()
    except Exception:
        pass


async def _fetch_public_channels_from_client(
    client: Any,
) -> tuple[list[RawCatalogEntry], int, bool]:
    """Читает диалоги и оставляет строго публичные broadcast-каналы (паритет 011)."""
    entries: list[RawCatalogEntry] = []
    seen: set[str] = set()
    skipped = 0
    truncated = False

    async for dialog in client.iter_dialogs():
        entity = getattr(dialog, "entity", None)
        if not is_public_broadcast_channel(entity):
            skipped += 1
            continue
        entry = _entity_to_entry(entity)
        if entry.external_id in seen:
            continue
        seen.add(entry.external_id)
        if len(entries) >= MAX_TELEGRAM_IMPORT_CHANNELS:
            truncated = True
            break
        entries.append(entry)

    return entries, skipped, truncated


async def start_telegram_import(
    *,
    phone: str,
    user_id: int,
    secret: str,
    settings: Settings | None = None,
    client_factory: Callable[[int, str, str], Any] | None = None,
) -> str:
    """Отправляет код входа Telegram и сохраняет зашифрованный handshake."""
    api_id, api_hash = _get_telegram_api_creds(settings)
    normalized_phone = normalize_phone(phone)
    phone_hash = hash_phone(normalized_phone)
    factory = client_factory or _default_client_factory

    client = factory(api_id, api_hash, "")
    await client.connect()
    try:
        try:
            sent = await client.send_code_request(normalized_phone)
        except Exception as exc:
            name = _exc_name(exc)
            if name == "FloodWaitError":
                raise TelegramImportFloodWaitError(_flood_seconds(exc)) from exc
            logger.warning("Ошибка send_code_request Telegram: %s", name)
            raise TelegramImportAuthError(
                "Не удалось отправить код подтверждения Telegram. "
                "Проверьте номер и попробуйте снова."
            ) from exc

        phone_code_hash = str(getattr(sent, "phone_code_hash", "") or "")
        string_session = str(client.session.save() or "")
    finally:
        await _safe_disconnect(client)

    return await save_tg_handshake(
        user_id=user_id,
        phone_hash=phone_hash,
        phone_code_hash=phone_code_hash,
        string_session=string_session,
        secret=secret,
        attempts=0,
    )


async def _fetch_password_hint(client: Any) -> str | None:
    try:
        from telethon.tl.functions.account import GetPasswordRequest

        pwd_info = await client(GetPasswordRequest())
        hint = getattr(pwd_info, "hint", None)
        return str(hint)[:128] if hint else None
    except Exception:
        return None


async def verify_telegram_code(
    *,
    handshake_id: str,
    phone: str,
    code: str,
    user_id: int,
    secret: str,
    settings: Settings | None = None,
    client_factory: Callable[[int, str, str], Any] | None = None,
) -> TelegramImportResult:
    """Проверяет код входа Telegram; при успехе читает каналы и делает log_out()."""
    api_id, api_hash = _get_telegram_api_creds(settings)
    normalized_phone = normalize_phone(phone)
    provided_hash = hash_phone(normalized_phone)
    factory = client_factory or _default_client_factory

    stored = await load_tg_handshake(handshake_id=handshake_id, user_id=user_id, secret=secret)
    if stored is None:
        raise TelegramImportHandshakeError(MSG_TG_HANDSHAKE_EXPIRED)

    stored_phone_hash = str(stored.get("phone_hash") or "")
    # Атомарно увеличиваем счётчик ДО сетевых проверок / client.sign_in.
    attempt = await increment_tg_handshake_attempts(handshake_id=handshake_id, is_password=False)
    if attempt > TG_MAX_ATTEMPTS:
        await delete_tg_handshake(handshake_id=handshake_id)
        raise TelegramImportHandshakeError(MSG_TG_MAX_ATTEMPTS)

    if not hmac.compare_digest(provided_hash, stored_phone_hash):
        if attempt >= TG_MAX_ATTEMPTS:
            await delete_tg_handshake(handshake_id=handshake_id)
            raise TelegramImportHandshakeError(MSG_TG_MAX_ATTEMPTS)
        raise TelegramImportHandshakeError(MSG_TG_PHONE_MISMATCH)

    string_session = str(stored.get("string_session") or "")
    phone_code_hash = str(stored.get("phone_code_hash") or "")
    signed_in = False
    client = factory(api_id, api_hash, string_session)
    await client.connect()
    try:
        try:
            await client.sign_in(
                phone=normalized_phone,
                code=code.strip(),
                phone_code_hash=phone_code_hash,
            )
            signed_in = True
        except Exception as exc:
            name = _exc_name(exc)
            if name == "SessionPasswordNeededError":
                updated_session = str(client.session.save() or string_session)
                password_hint = await _fetch_password_hint(client)
                await save_tg_handshake(
                    user_id=user_id,
                    phone_hash=stored_phone_hash,
                    phone_code_hash=phone_code_hash,
                    string_session=updated_session,
                    secret=secret,
                    attempts=0,
                    handshake_id=handshake_id,
                )
                return TelegramImportResult(
                    status="password_required",
                    password_hint=password_hint,
                )
            if name == "FloodWaitError":
                await delete_tg_handshake(handshake_id=handshake_id)
                raise TelegramImportFloodWaitError(_flood_seconds(exc)) from exc
            if name == "PhoneCodeExpiredError":
                await delete_tg_handshake(handshake_id=handshake_id)
                raise TelegramImportHandshakeError(MSG_TG_HANDSHAKE_EXPIRED) from exc
            if name == "PhoneCodeInvalidError":
                if attempt >= TG_MAX_ATTEMPTS:
                    await delete_tg_handshake(handshake_id=handshake_id)
                    raise TelegramImportHandshakeError(MSG_TG_MAX_ATTEMPTS) from exc
                raise TelegramImportAuthError(MSG_TG_INVALID_CODE) from exc
            logger.warning("Ошибка sign_in по коду Telegram: %s", name)
            await delete_tg_handshake(handshake_id=handshake_id)
            raise TelegramImportAuthError(MSG_TG_INVALID_CODE) from exc

        # Авторизация прошла: log_out() и удаление handshake гарантируются в finally.
        entries, skipped, truncated = await _fetch_public_channels_from_client(client)
        return TelegramImportResult(
            status="completed",
            items=entries,
            skipped_non_channel_count=skipped,
            truncated=truncated,
        )
    finally:
        if signed_in:
            try:
                await _safe_logout_and_disconnect(client)
            finally:
                await delete_tg_handshake(handshake_id=handshake_id)
        else:
            await _safe_disconnect(client)


async def verify_telegram_password(
    *,
    handshake_id: str,
    password: str,
    user_id: int,
    secret: str,
    settings: Settings | None = None,
    client_factory: Callable[[int, str, str], Any] | None = None,
) -> TelegramImportResult:
    """Проверяет 2FA облачный пароль Telegram; при успехе гарантирует log_out() и удаление."""
    api_id, api_hash = _get_telegram_api_creds(settings)
    factory = client_factory or _default_client_factory

    stored = await load_tg_handshake(handshake_id=handshake_id, user_id=user_id, secret=secret)
    if stored is None:
        raise TelegramImportHandshakeError(MSG_TG_HANDSHAKE_EXPIRED)

    # Атомарный счётчик попыток 2FA пароля (отдельный ключ от кода) ДО client.sign_in.
    attempt = await increment_tg_handshake_attempts(handshake_id=handshake_id, is_password=True)
    if attempt > TG_MAX_ATTEMPTS:
        await delete_tg_handshake(handshake_id=handshake_id)
        raise TelegramImportHandshakeError(MSG_TG_MAX_ATTEMPTS)

    string_session = str(stored.get("string_session") or "")

    signed_in = False
    client = factory(api_id, api_hash, string_session)
    await client.connect()
    try:
        try:
            await client.sign_in(password=password)
            signed_in = True
        except Exception as exc:
            name = _exc_name(exc)
            if name == "FloodWaitError":
                await delete_tg_handshake(handshake_id=handshake_id)
                raise TelegramImportFloodWaitError(_flood_seconds(exc)) from exc
            if name == "PasswordHashInvalidError":
                if attempt >= TG_MAX_ATTEMPTS:
                    await delete_tg_handshake(handshake_id=handshake_id)
                    raise TelegramImportHandshakeError(MSG_TG_MAX_ATTEMPTS) from exc
                raise TelegramImportAuthError(MSG_TG_INVALID_PASSWORD) from exc
            logger.warning("Ошибка sign_in по 2FA паролю Telegram: %s", name)
            await delete_tg_handshake(handshake_id=handshake_id)
            raise TelegramImportAuthError(MSG_TG_INVALID_PASSWORD) from exc

        entries, skipped, truncated = await _fetch_public_channels_from_client(client)
        return TelegramImportResult(
            status="completed",
            items=entries,
            skipped_non_channel_count=skipped,
            truncated=truncated,
        )
    finally:
        if signed_in:
            try:
                await _safe_logout_and_disconnect(client)
            finally:
                await delete_tg_handshake(handshake_id=handshake_id)
        else:
            await _safe_disconnect(client)


async def cancel_telegram_import(*, handshake_id: str, user_id: int, secret: str) -> None:
    """Немедленно удаляет временный handshake из Redis (с проверкой владельца)."""
    await delete_tg_handshake(handshake_id=handshake_id, user_id=user_id, secret=secret)
