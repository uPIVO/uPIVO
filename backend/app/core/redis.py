"""Ленивый singleton-клиент Redis с короткими таймаутами и хуком подмены для тестов."""

from __future__ import annotations

import threading
from typing import Any

import redis

from app.core.config import get_settings

REDIS_SOCKET_TIMEOUT_SECONDS = 1.0

_lock = threading.Lock()
_cached_url: str | None = None
_client: redis.Redis | None = None
_override: Any | None = None


def get_redis_client() -> Any:
    """Возвращает переопределённый тестовый клиент либо ленивый singleton Redis."""
    global _cached_url, _client
    with _lock:
        if _override is not None:
            return _override
        url = get_settings().redis_url.get_secret_value()
        if _client is None or _cached_url != url:
            _client = redis.Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
                socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
            )
            _cached_url = url
        return _client


def set_redis_client_override(client: Any | None) -> None:
    """Подменяет Redis-клиент в тестах (или сбрасывает подмену при передаче None)."""
    global _override
    with _lock:
        _override = client
