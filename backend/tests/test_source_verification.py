"""Тесты 24ч кэша Redis, rate limiting (15/8/30), in-memory fallback и гигиены ошибок (SR-007)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

import httpx
import pytest
from redis.exceptions import RedisError

from app.models.enums import SourceType

CHANNEL_ID = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
SANITIZED_503 = "Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту."


@dataclass(frozen=True)
class _ParsedStub:
    platform: SourceType
    canonical_url: str | None
    external_id: str | None
    default_name: str
    verification_kind: Literal["none", "youtube_channel", "habr_rss"]
    lookup_url: str | None
    cache_key: str | None


class _FakeRedis:
    """In-memory двойник Redis с поддержкой GET, SET(ex=...) и Lua EVAL fixed-window."""

    def __init__(self, *, fail_get: bool = False, fail_set: bool = False, fail_eval: bool = False):
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.counters: dict[str, int] = {}
        self.eval_calls: list[tuple[str, int, int]] = []
        self.fail_get = fail_get
        self.fail_set = fail_set
        self.fail_eval = fail_eval

    def get(self, key: str) -> str | None:
        if self.fail_get:
            raise RedisError("redis get unavailable")
        return self.store.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        if self.fail_set:
            raise RedisError("redis set unavailable")
        self.store[key] = value
        if ex is not None:
            self.ttls[key] = ex
        return True

    def eval(self, _script: str, numkeys: int, *args: Any) -> list[int]:
        if self.fail_eval:
            raise RedisError("redis eval unavailable")
        assert numkeys == 1
        key = str(args[0])
        # Поддерживаем оба порядка: (key, limit, window) или (key, window, limit).
        # Сохраняем key и window=60 для проверки атомарного вызова.
        window = int(args[2]) if len(args) >= 3 else int(args[1])
        self.eval_calls.append((key, numkeys, window))
        count = self.counters.get(key, 0) + 1
        self.counters[key] = count
        return [count, window]


def _yt_parsed(handle: str = "veritasium") -> _ParsedStub:
    return _ParsedStub(
        platform=SourceType.YOUTUBE,
        canonical_url=None,
        external_id=None,
        default_name=f"@{handle}",
        verification_kind="youtube_channel",
        lookup_url=f"https://www.youtube.com/@{handle}",
        cache_key=f"upivo:src:yt:v1:handle:{handle.lower()}",
    )


def _habr_parsed(
    external_id: str = "habr:hub:python",
    rss_url: str = "https://habr.com/ru/rss/hubs/python/articles/",
    default_name: str = "Habr · Хаб python",
) -> _ParsedStub:
    return _ParsedStub(
        platform=SourceType.HABR,
        canonical_url=rss_url,
        external_id=external_id,
        default_name=default_name,
        verification_kind="habr_rss",
        lookup_url=rss_url,
        cache_key=f"upivo:src:habr:v1:{external_id}",
    )


@pytest.fixture(autouse=True)
def _reset_limiters_and_redis():
    from app.core.rate_limit import reset_in_memory_rate_limits
    from app.core.redis import set_redis_client_override

    reset_in_memory_rate_limits()
    set_redis_client_override(None)
    yield
    reset_in_memory_rate_limits()
    set_redis_client_override(None)


# --- 1. Кэш 24ч и обход сети/квоты при cache hit ---


def test_none_verification_skips_redis_and_network(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import source_verification as sv

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("safe_fetch_bounded не должен вызываться для verification_kind='none'")

    monkeypatch.setattr(sv, "safe_fetch_bounded", _boom)
    parsed = _ParsedStub(
        platform=SourceType.TELEGRAM,
        canonical_url="https://t.me/durov",
        external_id="durov",
        default_name="@durov",
        verification_kind="none",
        lookup_url=None,
        cache_key=None,
    )

    result = sv.verify_and_resolve_source(parsed, actor=sv.GuestIP("203.0.113.1"))
    assert result.platform is SourceType.TELEGRAM
    assert result.canonical_url == "https://t.me/durov"
    assert result.external_id == "durov"
    assert result.name == "@durov"


def test_youtube_preview_then_attach_uses_24h_redis_cache_and_zero_quota_on_hit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.redis import set_redis_client_override
    from app.services import source_verification as sv

    fake_redis = _FakeRedis()
    set_redis_client_override(fake_redis)

    fetch_calls: list[dict[str, Any]] = []

    def _fake_fetch(url: str, **kwargs: Any) -> Any:
        from app.core.safe_http import SafeFetchResult

        fetch_calls.append({"url": url, "headers": kwargs.get("headers") or {}})
        html = (
            f'<html><head><title>Veritasium &amp; Co - YouTube</title>'
            f'<link rel="canonical" href="https://www.youtube.com/channel/{CHANNEL_ID}">'
            f"</head></html>"
        ).encode()
        return SafeFetchResult(
            status_code=200,
            final_url=f"https://www.youtube.com/channel/{CHANNEL_ID}",
            headers=httpx.Headers({"Content-Type": "text/html; charset=utf-8"}),
            body=html,
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)
    parsed = _yt_parsed("veritasium")

    first = sv.verify_and_resolve_source(parsed, actor=sv.AuthUser(42))
    assert first.canonical_url == f"https://www.youtube.com/channel/{CHANNEL_ID}"
    assert first.external_id == CHANNEL_ID
    assert first.name == "Veritasium & Co"
    assert len(fetch_calls) == 1
    assert fetch_calls[0]["headers"].get("Cookie") == "SOCS=CAI"

    cache_key = "upivo:src:yt:v1:handle:veritasium"
    assert cache_key in fake_redis.store
    assert fake_redis.ttls[cache_key] == 86400
    assert json.loads(fake_redis.store[cache_key]) == {
        "channel_id": CHANNEL_ID,
        "title": "Veritasium & Co",
    }
    evals_after_miss = len(fake_redis.eval_calls)
    assert evals_after_miss == 1

    # Повтор (attach) попадает в кэш: без HTTP и без расхода квоты.
    second = sv.verify_and_resolve_source(parsed, actor=sv.AuthUser(42))
    assert second == first
    assert len(fetch_calls) == 1
    assert len(fake_redis.eval_calls) == evals_after_miss


def test_habr_rss_verification_caches_24h_and_strips_habr_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.redis import set_redis_client_override
    from app.services import source_verification as sv

    fake_redis = _FakeRedis()
    set_redis_client_override(fake_redis)

    def _fake_fetch(url: str, **_kwargs: Any) -> Any:
        from app.core.safe_http import SafeFetchResult

        xml = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<rss version="2.0"><channel>'
            b"<title>\xd0\xa5\xd0\xb0\xd0\xb1\xd1\x80 / Python</title>"
            b"</channel></rss>"
        )
        return SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"Content-Type": "application/rss+xml; charset=utf-8"}),
            body=xml,
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)

    hub = sv.verify_and_resolve_source(_habr_parsed(), actor=sv.AuthUser(7))
    assert hub.external_id == "habr:hub:python"
    assert hub.canonical_url == "https://habr.com/ru/rss/hubs/python/articles/"
    assert hub.name == "Python"
    assert fake_redis.ttls["upivo:src:habr:v1:habr:hub:python"] == 86400

    general = sv.verify_and_resolve_source(
        _habr_parsed(
            external_id="habr:articles",
            rss_url="https://habr.com/ru/rss/articles/",
            default_name="Habr",
        ),
        actor=sv.AuthUser(7),
    )
    assert general.name == "Habr"


# --- 2. Rate limiting (15/min user, 8/min guest uncached, 30/min guest total) ---


def test_auth_user_uncached_rate_limit_15_per_min(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.redis import set_redis_client_override
    from app.services import source_verification as sv

    fake_redis = _FakeRedis()
    set_redis_client_override(fake_redis)

    def _fake_fetch(url: str, **_kwargs: Any) -> Any:
        from app.core.safe_http import SafeFetchResult

        return SafeFetchResult(
            status_code=200,
            final_url=f"https://www.youtube.com/channel/{CHANNEL_ID}",
            headers=httpx.Headers({"Content-Type": "text/html"}),
            body=b"<html><head><title>Ch - YouTube</title></head></html>",
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)

    for i in range(15):
        sv.verify_and_resolve_source(_yt_parsed(f"channel{i}"), actor=sv.AuthUser(101))

    with pytest.raises(sv.SourceRateLimitError) as exc_info:
        sv.verify_and_resolve_source(_yt_parsed("channel15"), actor=sv.AuthUser(101))

    assert exc_info.value.retry_after_seconds >= 1
    assert "Слишком много проверок источников" in str(exc_info.value)

    # При исчерпанной квоте уже закэшированный источник всё равно проходит.
    cached = sv.verify_and_resolve_source(_yt_parsed("channel0"), actor=sv.AuthUser(101))
    assert cached.external_id == CHANNEL_ID


def test_guest_ip_uncached_rate_limit_8_per_min(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.redis import set_redis_client_override
    from app.services import source_verification as sv

    fake_redis = _FakeRedis()
    set_redis_client_override(fake_redis)

    def _fake_fetch(_url: str, **_kwargs: Any) -> Any:
        from app.core.safe_http import SafeFetchResult

        return SafeFetchResult(
            status_code=200,
            final_url=f"https://www.youtube.com/channel/{CHANNEL_ID}",
            headers=httpx.Headers({"Content-Type": "text/html"}),
            body=b"<html><head><title>Ch - YouTube</title></head></html>",
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)

    for i in range(8):
        sv.verify_and_resolve_source(_yt_parsed(f"guest{i}"), actor=sv.GuestIP("203.0.113.5"))

    with pytest.raises(sv.SourceRateLimitError) as exc_info:
        sv.verify_and_resolve_source(_yt_parsed("guest8"), actor=sv.GuestIP("203.0.113.5"))

    assert exc_info.value.retry_after_seconds >= 1


def test_guest_coarse_rate_limit_30_per_min() -> None:
    from app.core.rate_limit import check_rate_limit
    from app.core.redis import set_redis_client_override

    fake_redis = _FakeRedis()
    set_redis_client_override(fake_redis)

    key = "upivo:rl:src_preview:ip:203.0.113.77"
    for _ in range(30):
        res = check_rate_limit(key, limit=30, window_seconds=60)
        assert res.allowed is True

    blocked = check_rate_limit(key, limit=30, window_seconds=60)
    assert blocked.allowed is False
    assert blocked.retry_after_seconds >= 1


# --- 3. Redis-down: bounded in-memory fallback ---


def test_redis_down_falls_back_to_bounded_in_memory_limiter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.redis import set_redis_client_override
    from app.services import source_verification as sv

    broken_redis = _FakeRedis(fail_get=True, fail_set=True, fail_eval=True)
    set_redis_client_override(broken_redis)

    def _fake_fetch(_url: str, **_kwargs: Any) -> Any:
        from app.core.safe_http import SafeFetchResult

        return SafeFetchResult(
            status_code=200,
            final_url=f"https://www.youtube.com/channel/{CHANNEL_ID}",
            headers=httpx.Headers({"Content-Type": "text/html"}),
            body=b"<html><head><title>Ch - YouTube</title></head></html>",
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)

    for i in range(8):
        res = sv.verify_and_resolve_source(_yt_parsed(f"down{i}"), actor=sv.GuestIP("198.51.100.9"))
        assert res.external_id == CHANNEL_ID

    with pytest.raises(sv.SourceRateLimitError) as exc_info:
        sv.verify_and_resolve_source(_yt_parsed("down8"), actor=sv.GuestIP("198.51.100.9"))
    assert exc_info.value.retry_after_seconds >= 1


def test_in_memory_rate_limiter_handles_over_10000_keys_safely() -> None:
    from app.core.rate_limit import check_rate_limit
    from app.core.redis import set_redis_client_override

    set_redis_client_override(_FakeRedis(fail_eval=True))

    for i in range(10_200):
        res = check_rate_limit(f"upivo:rl:test:{i}", limit=1, window_seconds=60)
        assert res.allowed is True

    # Новый ключ всё ещё ограничивается без деградации или исключений.
    first = check_rate_limit("upivo:rl:test:hot", limit=1, window_seconds=60)
    second = check_rate_limit("upivo:rl:test:hot", limit=1, window_seconds=60)
    assert first.allowed is True
    assert second.allowed is False
    assert second.retry_after_seconds >= 1


def test_redis_write_error_does_not_fail_successful_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.redis import set_redis_client_override
    from app.services import source_verification as sv

    set_redis_client_override(_FakeRedis(fail_set=True))

    def _fake_fetch(_url: str, **_kwargs: Any) -> Any:
        from app.core.safe_http import SafeFetchResult

        return SafeFetchResult(
            status_code=200,
            final_url=f"https://www.youtube.com/channel/{CHANNEL_ID}",
            headers=httpx.Headers({"Content-Type": "text/html"}),
            body=b"<html><head><title>Resilient - YouTube</title></head></html>",
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)

    res = sv.verify_and_resolve_source(_yt_parsed("resilient"), actor=sv.AuthUser(55))
    assert res.external_id == CHANNEL_ID
    assert res.name == "Resilient"


# --- 4. Гигиена ошибок (SR-007) и отсутствие кэширования отказов ---


@pytest.mark.parametrize("error_kind", ["ssrf", "upstream", "http_500", "http_429"])
def test_verification_sanitizes_internal_errors_and_does_not_cache(
    monkeypatch: pytest.MonkeyPatch, error_kind: str
) -> None:
    from app.core.redis import set_redis_client_override
    from app.core.safe_http import SafeFetchResult, SSRFBlockedError, UpstreamFetchError
    from app.services import source_verification as sv

    fake_redis = _FakeRedis()
    set_redis_client_override(fake_redis)

    def _fake_fetch(_url: str, **_kwargs: Any) -> Any:
        if error_kind == "ssrf":
            raise SSRFBlockedError("blocked 169.254.169.254 internal.corp")
        if error_kind == "upstream":
            raise UpstreamFetchError("proxy.internal:8080 10.0.0.5 Traceback")
        status = 500 if error_kind == "http_500" else 429
        return SafeFetchResult(
            status_code=status,
            final_url="https://www.youtube.com/@oops",
            headers=httpx.Headers({}),
            body=b"upstream error 10.0.0.5 internal.corp",
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)

    with pytest.raises(sv.SourceVerificationUnavailableError) as exc_info:
        sv.verify_and_resolve_source(_yt_parsed("oops"), actor=sv.AuthUser(1))

    msg = str(exc_info.value)
    assert msg == SANITIZED_503
    for secret in ("169.254.169.254", "10.0.0.5", "internal.corp", "proxy.internal", "Traceback"):
        assert secret not in msg
    assert fake_redis.store == {}


@pytest.mark.parametrize(
    "status_code,content_type,body",
    [
        (404, "text/html", b"not found"),
        (410, "text/html", b"gone"),
        (200, "text/html; charset=utf-8", b"<!DOCTYPE html><html><body>login</body></html>"),
        (
            200,
            "application/rss+xml",
            b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b"<rss><channel><title>&xxe;</title></channel></rss>",
        ),
    ],
)
def test_habr_invalid_or_missing_rss_raises_422_and_is_not_cached(
    monkeypatch: pytest.MonkeyPatch, status_code: int, content_type: str, body: bytes
) -> None:
    from app.core.redis import set_redis_client_override
    from app.core.safe_http import SafeFetchResult
    from app.services import source_verification as sv

    fake_redis = _FakeRedis()
    set_redis_client_override(fake_redis)

    def _fake_fetch(url: str, **_kwargs: Any) -> Any:
        return SafeFetchResult(
            status_code=status_code,
            final_url=url,
            headers=httpx.Headers({"Content-Type": content_type}),
            body=body,
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)

    with pytest.raises(sv.SourceVerificationNotFoundError) as exc_info:
        sv.verify_and_resolve_source(_habr_parsed("habr:hub:nonexistent"), actor=sv.AuthUser(2))

    assert "Лента Habr не найдена или недоступна" in str(exc_info.value)
    assert fake_redis.store == {}


def test_youtube_missing_channel_id_raises_422_and_is_not_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.redis import set_redis_client_override
    from app.core.safe_http import SafeFetchResult
    from app.services import source_verification as sv

    fake_redis = _FakeRedis()
    set_redis_client_override(fake_redis)

    def _fake_fetch(url: str, **_kwargs: Any) -> Any:
        return SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"Content-Type": "text/html"}),
            body=b"<html><head><title>404 Not Found</title></head></html>",
        )

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fake_fetch)

    with pytest.raises(sv.SourceVerificationNotFoundError) as exc_info:
        sv.verify_and_resolve_source(_yt_parsed("does_not_exist"), actor=sv.AuthUser(2))

    assert "YouTube-канал не найден" in str(exc_info.value)
    assert fake_redis.store == {}


def test_youtube_early_stop_handles_split_markers_and_identity_headers() -> None:
    from app.services import source_verification as sv

    assert sv.YOUTUBE_HEADERS["Accept-Encoding"] == "identity"
    assert sv.HABR_HEADERS["Accept-Encoding"] == "identity"

    predicate = sv._YouTubeEarlyStop()
    buf = bytearray(b"<html><head>" + b" " * 2000 + b'<meta property="og:title" ')
    assert predicate(buf) is False
    buf.extend(b'content="My Channel - YouTube">' + b" " * 2100)
    assert predicate(buf) is False
    buf.extend(f'<link rel="canonical" href="https://www.youtube.com/channel/{CHANNEL_ID}">'.encode())
    buf.extend(b" " * 2100)
    assert predicate(buf) is True
