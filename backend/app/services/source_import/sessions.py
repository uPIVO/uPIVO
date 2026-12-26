"""Временные Redis-хранилища для эфемерного импорта подписок (013)."""

from __future__ import annotations

import json
import logging
import secrets
from dataclasses import dataclass
from typing import Any

from redis.exceptions import RedisError

from app.core.redis import get_async_redis_client
from app.services.source_import.crypto import HandshakeDecryptionError, decrypt_json, encrypt_json

logger = logging.getLogger(__name__)

IMPORT_CANDIDATES_TTL_SECONDS = 900  # 15 минут
OAUTH_STATE_TTL_SECONDS = 600  # 10 минут
TG_HANDSHAKE_TTL_SECONDS = 300  # 5 минут
TG_HANDSHAKE_LOCK_TTL_SECONDS = 60  # 1 минута на выполнение verify-code / verify-password
TG_MAX_ATTEMPTS = 3

IMPORT_CANDIDATES_PREFIX = "upivo:import_candidates:"
OAUTH_STATE_PREFIX = "upivo:oauth_state:"
TG_HANDSHAKE_PREFIX = "upivo:tg_handshake:"
TG_HANDSHAKE_ATTEMPTS_PREFIX = "upivo:tg_handshake_attempts:"
TG_HANDSHAKE_PW_ATTEMPTS_PREFIX = "upivo:tg_handshake_pw_attempts:"
TG_HANDSHAKE_LOCK_PREFIX = "upivo:tg_handshake_lock:"

_GETDEL_LUA = """
local val = redis.call("GET", KEYS[1])
if val then
    redis.call("DEL", KEYS[1])
end
return val
"""

_INCR_EXPIRE_LUA = """
local count = redis.call("INCR", KEYS[1])
if count == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end
return count
"""

_RELEASE_LOCK_LUA = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
end
return 0
"""


class ImportSessionUnavailableError(RuntimeError):
    """Redis недоступен для временной сессии импорта."""


@dataclass(frozen=True, slots=True)
class StoredImportSession:
    """Прочитанная сессия кандидатов, принадлежащая текущему пользователю."""

    platform: str
    candidates: list[dict[str, Any]]
    skipped_count: int
    truncated: bool
    expires_in_seconds: int


def import_candidates_key(import_session_id: str) -> str:
    return f"{IMPORT_CANDIDATES_PREFIX}{import_session_id}"


def oauth_state_key(state_nonce: str) -> str:
    return f"{OAUTH_STATE_PREFIX}{state_nonce}"


def tg_handshake_key(handshake_id: str) -> str:
    return f"{TG_HANDSHAKE_PREFIX}{handshake_id}"


def tg_handshake_attempts_key(handshake_id: str, *, is_password: bool = False) -> str:
    prefix = TG_HANDSHAKE_PW_ATTEMPTS_PREFIX if is_password else TG_HANDSHAKE_ATTEMPTS_PREFIX
    return f"{prefix}{handshake_id}"


def tg_handshake_lock_key(handshake_id: str) -> str:
    return f"{TG_HANDSHAKE_LOCK_PREFIX}{handshake_id}"


async def _atomic_getdel(client: Any, key: str) -> str | None:
    """Атомарно читает и удаляет ключ (GETDEL с fallback на Lua или fake Redis)."""
    getdel = getattr(client, "getdel", None)
    if callable(getdel):
        try:
            raw = await getdel(key)
            return raw if isinstance(raw, str) else (raw.decode("utf-8") if raw else None)
        except RedisError as exc:
            msg = str(exc).lower()
            if "unknown command" not in msg and "getdel" not in msg:
                raise
    eval_fn = getattr(client, "eval", None)
    if callable(eval_fn):
        raw = await eval_fn(_GETDEL_LUA, 1, key)
        return raw if isinstance(raw, str) else (raw.decode("utf-8") if raw else None)
    # Fallback для минимальных fake-клиентов в unit-тестах.
    raw = await client.get(key)
    if raw is not None:
        await client.delete(key)
    return raw if isinstance(raw, str) else (raw.decode("utf-8") if raw else None)


# --- import_candidates:{import_session_id} ---


async def save_import_session(
    *,
    user_id: int,
    platform: str,
    candidates: list[dict[str, Any]],
    skipped_count: int = 0,
    truncated: bool = False,
    ttl_seconds: int = IMPORT_CANDIDATES_TTL_SECONDS,
) -> str:
    """Сохраняет нормализованных кандидатов (БЕЗ секретов) в Redis и возвращает ID сессии."""
    import_session_id = secrets.token_urlsafe(32)
    payload = {
        "user_id": int(user_id),
        "platform": platform,
        "candidates": candidates,
        "skipped_count": max(0, int(skipped_count)),
        "truncated": bool(truncated),
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    try:
        client = get_async_redis_client()
        await client.set(import_candidates_key(import_session_id), encoded, ex=int(ttl_seconds))
    except (RedisError, OSError) as exc:
        logger.warning("Не удалось сохранить import_candidates в Redis: %s", type(exc).__name__)
        raise ImportSessionUnavailableError(
            "Временное хранилище недоступно. Попробуйте снова через минуту."
        ) from exc
    return import_session_id


async def get_import_session(
    *,
    import_session_id: str,
    user_id: int,
) -> StoredImportSession | None:
    """Возвращает сессию кандидатов только если она принадлежит user_id, иначе None."""
    if not import_session_id or len(import_session_id) > 128:
        return None
    key = import_candidates_key(import_session_id)
    try:
        client = get_async_redis_client()
        raw = await client.get(key)
        if not raw:
            return None
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return None
        if int(parsed.get("user_id", -1)) != int(user_id):
            return None
        ttl_fn = getattr(client, "ttl", None)
        ttl_value = await ttl_fn(key) if callable(ttl_fn) else IMPORT_CANDIDATES_TTL_SECONDS
        expires_in = max(0, int(ttl_value)) if isinstance(ttl_value, int) and ttl_value > 0 else 0
    except (RedisError, OSError, ValueError, TypeError):
        return None

    raw_candidates = parsed.get("candidates")
    candidates = raw_candidates if isinstance(raw_candidates, list) else []
    return StoredImportSession(
        platform=str(parsed.get("platform") or ""),
        candidates=candidates,
        skipped_count=max(0, int(parsed.get("skipped_count") or 0)),
        truncated=bool(parsed.get("truncated", False)),
        expires_in_seconds=expires_in,
    )


async def delete_import_session(
    *,
    import_session_id: str,
    user_id: int,
) -> bool:
    """Удаляет сессию кандидатов только если она принадлежит user_id."""
    if not import_session_id or len(import_session_id) > 128:
        return False
    key = import_candidates_key(import_session_id)
    try:
        client = get_async_redis_client()
        raw = await client.get(key)
        if not raw:
            return False
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return False
        if int(parsed.get("user_id", -1)) != int(user_id):
            return False
        await client.delete(key)
        return True
    except (RedisError, OSError, ValueError, TypeError):
        return False


# --- oauth_state:{state_nonce} ---


async def save_oauth_state(
    *,
    user_id: int,
    platform: str,
    code_verifier: str,
    return_to: str,
    ttl_seconds: int = OAUTH_STATE_TTL_SECONDS,
) -> str:
    """Сохраняет одноразовый OAuth state в Redis и возвращает nonce."""
    state_nonce = secrets.token_urlsafe(32)
    payload = {
        "user_id": int(user_id),
        "platform": platform,
        "code_verifier": code_verifier,
        "return_to": return_to,
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    try:
        client = get_async_redis_client()
        await client.set(oauth_state_key(state_nonce), encoded, ex=int(ttl_seconds))
    except (RedisError, OSError) as exc:
        logger.warning("Не удалось сохранить oauth_state в Redis: %s", type(exc).__name__)
        raise ImportSessionUnavailableError(
            "Временное хранилище недоступно. Попробуйте снова через минуту."
        ) from exc
    return state_nonce


async def consume_oauth_state(
    *,
    state_nonce: str,
    user_id: int,
    platform: str,
) -> dict[str, Any] | None:
    """Атомарно забирает OAuth state и проверяет владельца и платформу."""
    if not state_nonce or len(state_nonce) > 256:
        return None
    key = oauth_state_key(state_nonce)
    try:
        client = get_async_redis_client()
        raw = await _atomic_getdel(client, key)
    except (RedisError, OSError) as exc:
        logger.warning("Не удалось прочитать oauth_state из Redis: %s", type(exc).__name__)
        return None
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    if int(parsed.get("user_id", -1)) != int(user_id):
        return None
    if str(parsed.get("platform") or "") != platform:
        return None
    return parsed


# --- tg_handshake:{handshake_id} ---


async def save_tg_handshake(
    *,
    user_id: int,
    phone_hash: str,
    phone_code_hash: str,
    string_session: str,
    secret: str,
    attempts: int = 0,
    handshake_id: str | None = None,
    ttl_seconds: int = TG_HANDSHAKE_TTL_SECONDS,
) -> str:
    """Сохраняет Fernet-зашифрованный Telegram handshake в Redis (без plaintext телефона)."""
    hid = handshake_id or secrets.token_urlsafe(32)
    payload = {
        "user_id": int(user_id),
        "phone_hash": phone_hash,
        "phone_code_hash": phone_code_hash,
        "string_session": string_session,
        "attempts": int(attempts),
    }
    encrypted = encrypt_json(payload, secret)
    try:
        client = get_async_redis_client()
        await client.set(tg_handshake_key(hid), encrypted, ex=int(ttl_seconds))
    except (RedisError, OSError) as exc:
        logger.warning("Не удалось сохранить tg_handshake в Redis: %s", type(exc).__name__)
        raise ImportSessionUnavailableError(
            "Временное хранилище недоступно. Попробуйте снова через минуту."
        ) from exc
    return hid


async def load_tg_handshake(
    *,
    handshake_id: str,
    user_id: int,
    secret: str,
) -> dict[str, Any] | None:
    """Загружает и расшифровывает tg_handshake, проверяя принадлежность user_id."""
    if not handshake_id or len(handshake_id) > 128:
        return None
    key = tg_handshake_key(handshake_id)
    try:
        client = get_async_redis_client()
        raw = await client.get(key)
    except (RedisError, OSError):
        return None
    if not raw:
        return None
    try:
        payload = decrypt_json(raw, secret)
    except HandshakeDecryptionError:
        logger.warning("Не удалось расшифровать tg_handshake; ключ будет удалён")
        await delete_tg_handshake(handshake_id=handshake_id)
        return None
    if int(payload.get("user_id", -1)) != int(user_id):
        return None
    return payload


async def increment_tg_handshake_attempts(
    *,
    handshake_id: str,
    is_password: bool = False,
    ttl_seconds: int = TG_HANDSHAKE_TTL_SECONDS,
) -> int:
    """Атомарно увеличивает счётчик попыток для кода или 2FA пароля Telegram."""
    key = tg_handshake_attempts_key(handshake_id, is_password=is_password)
    try:
        client = get_async_redis_client()
        eval_fn = getattr(client, "eval", None)
        if callable(eval_fn):
            raw = await eval_fn(_INCR_EXPIRE_LUA, 1, key, int(ttl_seconds))
            return int(raw)
        incr_fn = getattr(client, "incr", None)
        if callable(incr_fn):
            count = int(await incr_fn(key))
            if count == 1:
                expire_fn = getattr(client, "expire", None)
                if callable(expire_fn):
                    await expire_fn(key, int(ttl_seconds))
            return count
        # Fallback для минимальных fake-клиентов в unit-тестах.
        raw_val = await client.get(key)
        count = int(raw_val) + 1 if raw_val is not None else 1
        await client.set(key, str(count), ex=int(ttl_seconds))
        return count
    except (RedisError, OSError, ValueError, TypeError) as exc:
        logger.warning("Не удалось увеличить счётчик попыток Telegram: %s", type(exc).__name__)
        raise ImportSessionUnavailableError(
            "Временное хранилище недоступно. Попробуйте снова через минуту."
        ) from exc


async def delete_tg_handshake(
    *, handshake_id: str, user_id: int | None = None, secret: str | None = None
) -> bool:
    """Удаляет tg_handshake и счётчики попыток из Redis (с проверкой владельца)."""
    if not handshake_id or len(handshake_id) > 128:
        return False
    key = tg_handshake_key(handshake_id)
    try:
        client = get_async_redis_client()
        if user_id is not None and secret is not None:
            raw = await client.get(key)
            if not raw:
                return False
            try:
                payload = decrypt_json(raw, secret)
            except HandshakeDecryptionError:
                return False
            if int(payload.get("user_id", -1)) != int(user_id):
                return False
        await client.delete(key)
        await client.delete(tg_handshake_attempts_key(handshake_id, is_password=False))
        await client.delete(tg_handshake_attempts_key(handshake_id, is_password=True))
        return True
    except (RedisError, OSError):
        return False


async def acquire_tg_handshake_lock(
    *,
    handshake_id: str,
    ttl_seconds: int = TG_HANDSHAKE_LOCK_TTL_SECONDS,
) -> str | None:
    """Атомарно захватывает per-handshake lock (SET NX EX); возвращает токен или None."""
    if not handshake_id or len(handshake_id) > 128:
        return None
    token = secrets.token_urlsafe(24)
    key = tg_handshake_lock_key(handshake_id)
    try:
        client = get_async_redis_client()
        acquired = await client.set(key, token, ex=int(ttl_seconds), nx=True)
    except (RedisError, OSError) as exc:
        logger.warning("Не удалось захватить lock Telegram handshake: %s", type(exc).__name__)
        raise ImportSessionUnavailableError(
            "Временное хранилище недоступно. Попробуйте снова через минуту."
        ) from exc
    return token if acquired else None


async def release_tg_handshake_lock(*, handshake_id: str, token: str) -> None:
    """Освобождает per-handshake lock только если токен владельца совпадает."""
    if not handshake_id or not token:
        return
    key = tg_handshake_lock_key(handshake_id)
    try:
        client = get_async_redis_client()
        eval_fn = getattr(client, "eval", None)
        if callable(eval_fn):
            await eval_fn(_RELEASE_LOCK_LUA, 1, key, token)
            return
        raw = await client.get(key)
        current = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        if current == token:
            await client.delete(key)
    except (RedisError, OSError):
        logger.debug("Не удалось освободить lock Telegram handshake", exc_info=True)
