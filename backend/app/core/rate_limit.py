"""Атомарный fixed-window rate limiter в Redis (Lua) с bounded in-memory fallback."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

from redis.exceptions import RedisError

from app.core.redis import get_async_redis_client, get_redis_client

logger = logging.getLogger(__name__)

MAX_IN_MEMORY_KEYS = 10_000

_FIXED_WINDOW_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end
local ttl = redis.call("TTL", KEYS[1])
if ttl < 0 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
    ttl = tonumber(ARGV[1])
end
return {current, ttl}
"""


@dataclass(frozen=True)
class RateLimitResult:
    """Результат проверки fixed-window квоты."""

    allowed: bool
    retry_after_seconds: int
    count: int


_fallback_lock = threading.Lock()
_fallback_buckets: OrderedDict[str, tuple[int, float]] = OrderedDict()


def _check_in_memory(key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
    now = time.monotonic()
    with _fallback_lock:
        entry = _fallback_buckets.get(key)
        if entry is not None:
            count, expires_at = entry
            if expires_at > now:
                new_count = count + 1
                _fallback_buckets[key] = (new_count, expires_at)
                _fallback_buckets.move_to_end(key)
                allowed = new_count <= limit
                retry_after = 0 if allowed else max(1, math.ceil(expires_at - now))
                return RateLimitResult(
                    allowed=allowed,
                    retry_after_seconds=retry_after,
                    count=new_count,
                )
            del _fallback_buckets[key]

        # Очищаем истёкшие/старейшие записи с начала OrderedDict за O(1) амортизированно.
        while len(_fallback_buckets) >= MAX_IN_MEMORY_KEYS:
            _fallback_buckets.popitem(last=False)

        expires_at = now + window_seconds
        _fallback_buckets[key] = (1, expires_at)
        allowed = 1 <= limit
        retry_after = 0 if allowed else max(1, window_seconds)
        return RateLimitResult(allowed=allowed, retry_after_seconds=retry_after, count=1)


def check_rate_limit(key: str, *, limit: int, window_seconds: int = 60) -> RateLimitResult:
    """Проверяет и увеличивает счётчик fixed-window квоты в Redis с fallback в память."""
    if limit < 1:
        raise ValueError("limit должен быть положительным")
    if window_seconds < 1:
        raise ValueError("window_seconds должен быть положительным")

    try:
        client = get_redis_client()
        raw = client.eval(_FIXED_WINDOW_LUA, 1, key, window_seconds)
        if not isinstance(raw, (list, tuple)) or len(raw) < 2:
            raise RedisError("unexpected lua rate-limit response")
        count = int(raw[0])
        ttl = int(raw[1])
    except (RedisError, OSError, ValueError, TypeError):
        logger.warning("Redis недоступен для rate limiting; используется in-memory fallback.")
        return _check_in_memory(key, limit=limit, window_seconds=window_seconds)

    allowed = count <= limit
    retry_after = 0 if allowed else max(1, ttl if ttl > 0 else window_seconds)
    return RateLimitResult(allowed=allowed, retry_after_seconds=retry_after, count=count)


async def check_rate_limit_async(
    key: str,
    *,
    limit: int,
    window_seconds: int = 60,
) -> RateLimitResult:
    """Асинхронно проверяет и увеличивает счётчик fixed-window квоты в Redis с fallback в память."""
    if limit < 1:
        raise ValueError("limit должен быть положительным")
    if window_seconds < 1:
        raise ValueError("window_seconds должен быть положительным")

    try:
        client = get_async_redis_client()
        eval_fn = getattr(client, "eval", None)
        if not callable(eval_fn):
            return _check_in_memory(key, limit=limit, window_seconds=window_seconds)
        raw = await eval_fn(_FIXED_WINDOW_LUA, 1, key, window_seconds)
        if not isinstance(raw, (list, tuple)) or len(raw) < 2:
            raise RedisError("unexpected lua rate-limit response")
        count = int(raw[0])
        ttl = int(raw[1])
    except (RedisError, OSError, ValueError, TypeError):
        logger.warning("Redis недоступен для rate limiting; используется in-memory fallback.")
        return _check_in_memory(key, limit=limit, window_seconds=window_seconds)

    allowed = count <= limit
    retry_after = 0 if allowed else max(1, ttl if ttl > 0 else window_seconds)
    return RateLimitResult(allowed=allowed, retry_after_seconds=retry_after, count=count)


def reset_in_memory_rate_limits() -> None:
    """Сбрасывает локальные in-memory счётчики (для изоляции тестов)."""
    with _fallback_lock:
        _fallback_buckets.clear()
