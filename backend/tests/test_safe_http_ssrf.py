"""Критические negative-тесты SSRF, DNS-rebinding, редиректов, лимитов и безопасного XML."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterable
from typing import Any

import httpcore
import httpx
import pytest

YOUTUBE_HOSTS = frozenset(
    {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
)
HABR_HOSTS = frozenset({"habr.com", "www.habr.com", "m.habr.com"})
PUBLIC_IPV4 = "93.184.216.34"
PUBLIC_IPV6 = "2606:2800:220:1:248:1893:25c8:1946"


def _safe_http():
    from app.core import safe_http

    return safe_http


class _FakeNetworkStream(httpcore.NetworkStream):
    """Минимальный fake TCP/TLS поток для проверки SNI, Host и стриминга без сети."""

    def __init__(self, response_bytes: bytes = b"") -> None:
        self.tls_server_hostnames: list[str | None] = []
        self.written: bytearray = bytearray()
        self._response = bytearray(response_bytes)
        self.closed = False

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if not self._response:
            return b""
        chunk = bytes(self._response[:max_bytes])
        del self._response[:max_bytes]
        return chunk

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.written.extend(buffer)

    def close(self) -> None:
        self.closed = True

    def start_tls(
        self,
        ssl_context: Any,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        self.tls_server_hostnames.append(server_hostname)
        return self

    def get_extra_info(self, info: str) -> Any:
        return None


class _FakeNetworkBackend(httpcore.NetworkBackend):
    """Записывает все вызовы connect_tcp и connect_unix_socket без реальной сети."""

    def __init__(self, response_bytes: bytes | None = None) -> None:
        self.tcp_calls: list[tuple[str, int]] = []
        self.unix_calls: list[str] = []
        self.streams: list[_FakeNetworkStream] = []
        self._response_bytes = (
            response_bytes
            if response_bytes is not None
            else (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/plain\r\n"
                b"Content-Length: 2\r\n"
                b"Connection: close\r\n\r\nok"
            )
        )

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        self.tcp_calls.append((host, port))
        stream = _FakeNetworkStream(self._response_bytes)
        self.streams.append(stream)
        return stream

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        self.unix_calls.append(path)
        raise AssertionError("connect_unix_socket не должен вызываться")

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class _SlowChunkStream(httpx.SyncByteStream):
    """Синхронный поток, выдающий чанки с задержкой для проверки deadline."""

    def __init__(self, chunk: bytes, count: int, delay: float) -> None:
        self._chunk = chunk
        self._count = count
        self._delay = delay

    def __iter__(self):
        for _ in range(self._count):
            time.sleep(self._delay)
            yield self._chunk


class _InfiniteChunkStream(httpx.SyncByteStream):
    """Синхронный поток без Content-Length, превышающий лимит 2 MB."""

    def __init__(self, chunk_size: int = 64 * 1024, max_chunks: int = 128) -> None:
        self._chunk = b"a" * chunk_size
        self._max_chunks = max_chunks
        self.chunks_yielded = 0

    def __iter__(self):
        for _ in range(self._max_chunks):
            self.chunks_yielded += 1
            yield self._chunk


# --- 1. validate_outbound_url ---


@pytest.mark.parametrize(
    "url,expected_host",
    [
        ("https://www.youtube.com/@veritasium", "www.youtube.com"),
        ("https://YOUTUBE.COM:443/@veritasium", "youtube.com"),
        ("https://m.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw", "m.youtube.com"),
    ],
)
def test_validate_outbound_url_accepts_allowlisted_https(url: str, expected_host: str) -> None:
    safe_http = _safe_http()
    normalized = safe_http.validate_outbound_url(url, YOUTUBE_HOSTS)
    assert expected_host in normalized
    assert normalized.startswith("https://")


@pytest.mark.parametrize(
    "bad_url,forbidden_leak",
    [
        ("https://evil.example/@veritasium", "evil.example"),
        ("https://evil.youtube.com/@veritasium", "evil.youtube.com"),
        ("https://youtube.com./@veritasium", "youtube.com."),
        ("https://xn--youtbe-9ve.com/@veritasium", "xn--youtbe-9ve.com"),
        ("https://142.250.74.78/@veritasium", "142.250.74.78"),
        ("https://[2606:2800:220:1:248:1893:25c8:1946]/@x", "2606:2800"),
        ("http://www.youtube.com/@veritasium", "http://"),
        ("file:///etc/passwd", "/etc/passwd"),
        ("ftp://www.youtube.com/@veritasium", "ftp://"),
        ("javascript:alert(1)", "alert(1)"),
        ("https://youtube.com@evil.example/@veritasium", "evil.example"),
        ("https://secretuser:secretpass@www.youtube.com/@x", "secretpass"),
        ("https://www.youtube.com:8443/@veritasium", "8443"),
        ("https://www.youtube.com:80/@veritasium", ":80"),
        (r"https://youtube.com\@evil.example/@x", "evil.example"),
        ("https://www.youtube.com/bad\r\nheader", "\r\n"),
        ("https://www.youtube.com/\x00bad", "\x00"),
        ("", ""),
    ],
)
def test_validate_outbound_url_blocks_invalid_and_does_not_leak(
    bad_url: str, forbidden_leak: str
) -> None:
    safe_http = _safe_http()
    with pytest.raises(safe_http.SSRFBlockedError) as exc_info:
        safe_http.validate_outbound_url(bad_url, YOUTUBE_HOSTS)
    message = str(exc_info.value)
    if forbidden_leak:
        assert forbidden_leak not in message


# --- 2. is_public_ip ---


@pytest.mark.parametrize(
    "ip",
    [
        PUBLIC_IPV4,
        "1.1.1.1",
        "8.8.8.8",
        PUBLIC_IPV6,
    ],
)
def test_is_public_ip_allows_global_unicast(ip: str) -> None:
    safe_http = _safe_http()
    assert safe_http.is_public_ip(ip) is True


@pytest.mark.parametrize(
    "ip",
    [
        # Loopback
        "127.0.0.1",
        "127.0.0.2",
        "::1",
        # RFC 1918
        "10.0.0.1",
        "172.16.0.5",
        "192.168.1.1",
        # Link-local / cloud metadata
        "169.254.169.254",
        "fe80::1",
        # CGNAT (RFC 6598)
        "100.64.0.1",
        "100.127.255.254",
        # Unspecified
        "0.0.0.0",
        "::",
        # Multicast
        "224.0.0.1",
        "ff02::1",
        # Reserved / documentation
        "192.0.2.1",
        "198.51.100.1",
        "203.0.113.1",
        "2001:db8::1",
        "240.0.0.1",
        # IPv4-mapped IPv6
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "::ffff:10.0.0.1",
        "::ffff:100.64.0.1",
        # 6to4 / Teredo / NAT64 / IPv4-translated
        "2002:7f00:0001::1",
        "2001:0000:4136:e378:8000:63bf:3fff:fdd2",
        "64:ff9b::127.0.0.1",
        "64:ff9b::169.254.169.254",
        "64:ff9b:1::10.0.0.1",
        "::ffff:0:127.0.0.1",
        # Invalid strings
        "not-an-ip",
        "",
    ],
)
def test_is_public_ip_blocks_non_public_and_wrapped_addresses(ip: str) -> None:
    safe_http = _safe_http()
    assert safe_http.is_public_ip(ip) is False


# --- 3. PinnedPublicIPNetworkBackend (DNS rebinding, pinning, SNI, Host, unix socket) ---


@pytest.mark.parametrize(
    "resolved_ips",
    [
        [],
        ["127.0.0.1"],
        ["::1"],
        ["10.0.0.1"],
        ["172.16.0.5"],
        ["192.168.1.1"],
        ["169.254.169.254"],
        ["100.64.0.1"],
        ["fe80::1"],
        ["::ffff:127.0.0.1"],
        ["::ffff:169.254.169.254"],
        ["64:ff9b::127.0.0.1"],
        # Смешанные ответы DNS (public + private) должны отклоняться целиком.
        [PUBLIC_IPV4, "127.0.0.1"],
        [PUBLIC_IPV4, "169.254.169.254"],
        [PUBLIC_IPV4, "100.64.0.1"],
        [PUBLIC_IPV4, "::ffff:127.0.0.1"],
    ],
)
def test_pinned_backend_blocks_private_and_mixed_dns_without_connecting(
    resolved_ips: list[str],
) -> None:
    safe_http = _safe_http()
    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=YOUTUBE_HOSTS,
        dns_resolver=lambda _host, _port: resolved_ips,
        inner_backend=inner,
    )

    with pytest.raises(safe_http.SSRFBlockedError) as exc_info:
        backend.connect_tcp("www.youtube.com", 443)

    assert inner.tcp_calls == []
    for bad_ip in resolved_ips:
        if bad_ip != PUBLIC_IPV4:
            assert bad_ip not in str(exc_info.value)


def test_pinned_backend_blocks_disallowed_host_and_port_before_dns() -> None:
    safe_http = _safe_http()
    dns_called = False

    def _dns(_host: str, _port: int) -> list[str]:
        nonlocal dns_called
        dns_called = True
        return [PUBLIC_IPV4]

    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=YOUTUBE_HOSTS,
        dns_resolver=_dns,
        inner_backend=inner,
    )

    with pytest.raises(safe_http.SSRFBlockedError):
        backend.connect_tcp("evil.example", 443)
    with pytest.raises(safe_http.SSRFBlockedError):
        backend.connect_tcp("www.youtube.com", 8443)

    assert dns_called is False
    assert inner.tcp_calls == []


def test_pinned_backend_blocks_unix_socket_unconditionally() -> None:
    safe_http = _safe_http()
    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=YOUTUBE_HOSTS,
        dns_resolver=lambda _host, _port: [PUBLIC_IPV4],
        inner_backend=inner,
    )

    with pytest.raises(safe_http.SSRFBlockedError):
        backend.connect_unix_socket("/var/run/docker.sock")

    assert inner.unix_calls == []


def test_safe_transport_pins_ip_preserves_sni_and_host_and_ignores_env_proxies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    safe_http = _safe_http()
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:19999")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:19999")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:19999")

    inner = _FakeNetworkBackend()
    transport = safe_http.SafeHTTPTransport(
        allowed_hosts=YOUTUBE_HOSTS,
        dns_resolver=lambda host, port: (
            [PUBLIC_IPV4] if (host, port) == ("www.youtube.com", 443) else []
        ),
        inner_backend=inner,
    )

    assert isinstance(transport._pool, httpcore.ConnectionPool)
    assert not isinstance(transport._pool, (httpcore.HTTPProxy, httpcore.SOCKSProxy))

    result = safe_http.safe_fetch_bounded(
        "https://www.youtube.com/@veritasium",
        allowed_hosts=YOUTUBE_HOSTS,
        transport=transport,
    )

    assert result.status_code == 200
    assert inner.tcp_calls == [(PUBLIC_IPV4, 443)]
    assert len(inner.streams) == 1
    stream = inner.streams[0]
    assert stream.tls_server_hostnames == ["www.youtube.com"]
    assert b"host: www.youtube.com\r\n" in bytes(stream.written).lower()


def test_pinned_backend_passes_bare_ipv6_without_brackets() -> None:
    safe_http = _safe_http()
    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=YOUTUBE_HOSTS,
        dns_resolver=lambda _host, _port: [PUBLIC_IPV6],
        inner_backend=inner,
    )

    backend.connect_tcp("www.youtube.com", 443)

    assert inner.tcp_calls == [(PUBLIC_IPV6, 443)]
    assert not inner.tcp_calls[0][0].startswith("[")


# --- 4. Ручные редиректы ---


@pytest.mark.parametrize(
    "location,forbidden_leak",
    [
        ("https://consent.youtube.com/m?continue=x", "consent.youtube.com"),
        ("https://evil.example/steal", "evil.example"),
        ("http://www.youtube.com/@veritasium", "http://"),
        ("https://www.youtube.com:8443/@veritasium", "8443"),
        ("https://youtube.com@evil.example/@x", "evil.example"),
    ],
)
def test_safe_fetch_blocks_disallowed_redirects_without_leaking_target(
    location: str, forbidden_leak: str
) -> None:
    safe_http = _safe_http()
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": location})

    with pytest.raises(safe_http.SSRFBlockedError) as exc_info:
        safe_http.safe_fetch_bounded(
            "https://www.youtube.com/@veritasium",
            allowed_hosts=YOUTUBE_HOSTS,
            transport=httpx.MockTransport(_handler),
        )

    assert len(calls) == 1
    assert forbidden_leak not in str(exc_info.value)


def test_safe_fetch_blocks_redirect_to_host_resolving_to_private_ip() -> None:
    safe_http = _safe_http()
    inner = _FakeNetworkBackend(
        b"HTTP/1.1 302 Found\r\n"
        b"Location: https://m.youtube.com/@internal\r\n"
        b"Content-Length: 0\r\n"
        b"Connection: close\r\n\r\n"
    )

    def _dns(host: str, _port: int) -> list[str]:
        if host == "www.youtube.com":
            return [PUBLIC_IPV4]
        return ["127.0.0.1"]

    transport = safe_http.SafeHTTPTransport(
        allowed_hosts=YOUTUBE_HOSTS,
        dns_resolver=_dns,
        inner_backend=inner,
    )

    with pytest.raises(safe_http.SSRFBlockedError) as exc_info:
        safe_http.safe_fetch_bounded(
            "https://www.youtube.com/@veritasium",
            allowed_hosts=YOUTUBE_HOSTS,
            transport=transport,
        )

    assert inner.tcp_calls == [(PUBLIC_IPV4, 443)]
    assert "127.0.0.1" not in str(exc_info.value)


def test_safe_fetch_blocks_more_than_five_redirects() -> None:
    safe_http = _safe_http()
    hops = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal hops
        hops += 1
        return httpx.Response(302, headers={"Location": f"https://www.youtube.com/@hop{hops}"})

    with pytest.raises(safe_http.SafeHTTPError):
        safe_http.safe_fetch_bounded(
            "https://www.youtube.com/@start",
            allowed_hosts=YOUTUBE_HOSTS,
            max_redirects=5,
            transport=httpx.MockTransport(_handler),
        )

    assert hops == 6


def test_safe_fetch_allows_valid_relative_redirect_within_limit() -> None:
    safe_http = _safe_http()
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(
                301,
                headers={"Location": "/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw"},
            )
        return httpx.Response(200, text="ok")

    result = safe_http.safe_fetch_bounded(
        "https://www.youtube.com/@veritasium",
        allowed_hosts=YOUTUBE_HOSTS,
        max_redirects=5,
        transport=httpx.MockTransport(_handler),
    )

    assert result.status_code == 200
    assert result.final_url == "https://www.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw"
    assert len(calls) == 2


# --- 5. Ограничение размера тела (2 MB), deadline (10 s) и early_stop ---


def test_safe_fetch_rejects_content_length_over_2mb_before_reading() -> None:
    safe_http = _safe_http()
    stream = _InfiniteChunkStream()

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Length": str(2 * 1024 * 1024 + 1)},
            stream=stream,
        )

    with pytest.raises(safe_http.UpstreamFetchError):
        safe_http.safe_fetch_bounded(
            "https://habr.com/ru/rss/articles/",
            allowed_hosts=HABR_HOSTS,
            transport=httpx.MockTransport(_handler),
        )

    assert stream.chunks_yielded == 0


def test_safe_fetch_aborts_streaming_body_over_2mb_without_content_length() -> None:
    safe_http = _safe_http()
    stream = _InfiniteChunkStream(chunk_size=128 * 1024, max_chunks=64)

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream)

    with pytest.raises(safe_http.UpstreamFetchError):
        safe_http.safe_fetch_bounded(
            "https://habr.com/ru/rss/articles/",
            allowed_hosts=HABR_HOSTS,
            max_bytes=2 * 1024 * 1024,
            transport=httpx.MockTransport(_handler),
        )

    assert stream.chunks_yielded < 64


def test_safe_fetch_aborts_when_deadline_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    safe_http = _safe_http()
    clock_lock = threading.Lock()
    current = 100.0

    def _fake_monotonic() -> float:
        nonlocal current
        with clock_lock:
            val = current
            current += 6.0
            return val

    monkeypatch.setattr(safe_http.time, "monotonic", _fake_monotonic)

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=_SlowChunkStream(b"chunk", count=10, delay=0.0))

    with pytest.raises(safe_http.UpstreamFetchError):
        safe_http.safe_fetch_bounded(
            "https://www.youtube.com/@veritasium",
            allowed_hosts=YOUTUBE_HOSTS,
            timeout_seconds=10.0,
            transport=httpx.MockTransport(_handler),
        )


def test_safe_fetch_supports_early_stop_predicate() -> None:
    safe_http = _safe_http()
    stream = _InfiniteChunkStream(chunk_size=1024, max_chunks=50)

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream)

    result = safe_http.safe_fetch_bounded(
        "https://www.youtube.com/@veritasium",
        allowed_hosts=YOUTUBE_HOSTS,
        early_stop=lambda buf: len(buf) >= 2048,
        transport=httpx.MockTransport(_handler),
    )

    assert result.status_code == 200
    assert len(result.body) >= 2048
    assert stream.chunks_yielded < 10


def test_safe_fetch_sends_identity_accept_encoding_by_default() -> None:
    safe_http = _safe_http()
    seen_encoding: list[str | None] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_encoding.append(request.headers.get("accept-encoding"))
        return httpx.Response(200, text="ok")

    result = safe_http.safe_fetch_bounded(
        "https://www.youtube.com/@veritasium",
        allowed_hosts=YOUTUBE_HOSTS,
        transport=httpx.MockTransport(_handler),
    )
    assert result.status_code == 200
    assert seen_encoding == ["identity"]


def test_safe_fetch_skips_body_on_non_200_when_read_body_only_on_200() -> None:
    safe_http = _safe_http()
    stream = _InfiniteChunkStream(chunk_size=64 * 1024, max_chunks=10)

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            headers={"Content-Length": str(10 * 1024 * 1024)},
            stream=stream,
        )

    result = safe_http.safe_fetch_bounded(
        "https://habr.com/ru/rss/articles/",
        allowed_hosts=HABR_HOSTS,
        read_body_only_on_200=True,
        transport=httpx.MockTransport(_handler),
    )
    assert result.status_code == 404
    assert result.body == b""
    assert stream.chunks_yielded == 0


# --- 6. Защита Expat XML (XXE / DTD / billion laughs) и 200 text/html ---


def test_parse_safe_xml_accepts_valid_rss() -> None:
    safe_http = _safe_http()
    payload = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b"<rss version=\"2.0\"><channel><title>Habr / Python</title>"
        b"<item><title>Post</title><link>https://habr.com/ru/articles/1/</link></item>"
        b"</channel></rss>"
    )
    root = safe_http.parse_safe_xml(payload)
    assert root.tag == "rss"
    channel = root.find("channel")
    assert channel is not None
    assert channel.findtext("title") == "Habr / Python"


@pytest.mark.parametrize(
    "payload",
    [
        # XXE с внешним SYSTEM entity
        (
            b'<?xml version="1.0"?>'
            b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b"<rss><channel><title>&xxe;</title></channel></rss>"
        ),
        # Billion laughs (вложенные сущности)
        (
            b'<?xml version="1.0"?>'
            b'<!DOCTYPE lolz ['
            b'<!ENTITY lol "lol">'
            b'<!ENTITY lol1 "&lol;&lol;&lol;&lol;&lol;">'
            b'<!ENTITY lol2 "&lol1;&lol1;&lol1;&lol1;&lol1;">'
            b"]>"
            b"<rss><channel><title>&lol2;</title></channel></rss>"
        ),
        # HTML-страница 200 text/html с DOCTYPE
        b"<!DOCTYPE html><html><head><title>Login</title></head><body>ok</body></html>",
        # HTML-страница 200 text/html без DOCTYPE
        b"<html><body>Not an RSS feed</body></html>",
        # Atom вместо RSS
        b'<?xml version="1.0"?><feed><title>Not RSS</title></feed>',
        # RSS без элемента <channel>
        b'<?xml version="1.0"?><rss version="2.0"></rss>',
        # Пустой и битый XML
        b"",
        b"<rss><channel><title>broken",
    ],
)
def test_parse_safe_xml_rejects_dtd_entities_html_and_invalid_rss(payload: bytes) -> None:
    safe_http = _safe_http()
    with pytest.raises(safe_http.InvalidRssPayloadError):
        safe_http.parse_safe_xml(payload)


def test_200_text_html_response_rejected_by_safe_xml_parser() -> None:
    safe_http = _safe_http()

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            text="<!DOCTYPE html><html><body>Habr error page</body></html>",
        )

    result = safe_http.safe_fetch_bounded(
        "https://habr.com/ru/rss/users/example/publications/articles/",
        allowed_hosts=HABR_HOSTS,
        transport=httpx.MockTransport(_handler),
    )
    assert result.status_code == 200
    assert "text/html" in result.headers.get("content-type", "")
    with pytest.raises(safe_http.InvalidRssPayloadError):
        safe_http.parse_safe_xml(result.body)


# --- 7. Telegram allowlist (t.me, telegram.me), редиректы, IP и Accept-Language ---


@pytest.mark.parametrize(
    ("url", "expected_host"),
    [
        ("https://t.me/telegram", "t.me"),
        ("https://telegram.me/telegram", "telegram.me"),
        ("https://T.ME:443/telegram", "t.me"),
    ],
)
def test_validate_outbound_url_allows_telegram_web_hosts(url: str, expected_host: str) -> None:
    from app.services.source_verification import TELEGRAM_WEB_HOSTS

    safe_http = _safe_http()
    normalized = safe_http.validate_outbound_url(url, TELEGRAM_WEB_HOSTS)
    assert normalized.startswith(f"https://{expected_host}/")


@pytest.mark.parametrize(
    ("bad_url", "forbidden_leak"),
    [
        ("http://t.me/telegram", "http://"),
        ("https://core.telegram.org/api", "core.telegram.org"),
        ("https://evil.com/telegram", "evil.com"),
        ("https://www.t.me/telegram", "www.t.me"),
        ("https://t.me:8443/telegram", "8443"),
    ],
)
def test_validate_outbound_url_blocks_disallowed_telegram_hosts(
    bad_url: str, forbidden_leak: str
) -> None:
    from app.services.source_verification import TELEGRAM_WEB_HOSTS

    safe_http = _safe_http()
    with pytest.raises(safe_http.SSRFBlockedError) as exc_info:
        safe_http.validate_outbound_url(bad_url, TELEGRAM_WEB_HOSTS)
    assert forbidden_leak not in str(exc_info.value)


@pytest.mark.parametrize(
    ("location", "forbidden_leak"),
    [
        ("https://evil.com/steal", "evil.com"),
        ("https://core.telegram.org/api", "core.telegram.org"),
        ("http://t.me/telegram", "http://"),
    ],
)
def test_safe_fetch_blocks_disallowed_redirects_from_tme(
    location: str, forbidden_leak: str
) -> None:
    from app.services.source_verification import TELEGRAM_WEB_HOSTS

    safe_http = _safe_http()
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": location})

    with pytest.raises(safe_http.SSRFBlockedError) as exc_info:
        safe_http.safe_fetch_bounded(
            "https://t.me/telegram",
            allowed_hosts=TELEGRAM_WEB_HOSTS,
            transport=httpx.MockTransport(_handler),
        )

    assert len(calls) == 1
    assert forbidden_leak not in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_ip",
    [
        "127.0.0.1",
        "169.254.169.254",
        "10.0.0.1",
        "::ffff:127.0.0.1",
    ],
)
def test_pinned_backend_blocks_non_public_ips_for_tme(bad_ip: str) -> None:
    from app.services.source_verification import TELEGRAM_WEB_HOSTS

    safe_http = _safe_http()
    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=TELEGRAM_WEB_HOSTS,
        dns_resolver=lambda _host, _port: [bad_ip],
        inner_backend=inner,
    )

    with pytest.raises(safe_http.SSRFBlockedError) as exc_info:
        backend.connect_tcp("t.me", 443)

    assert inner.tcp_calls == []
    assert bad_ip not in str(exc_info.value)


def test_telegram_headers_send_en_us_accept_language_and_ssrf_maps_to_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import source_verification as sv

    safe_http = _safe_http()
    seen_headers: list[dict[str, str]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        return httpx.Response(302, headers={"Location": "https://evil.com/phish"})

    real_fetch = safe_http.safe_fetch_bounded

    def _fetch_with_mock_transport(url: str, **kwargs: Any) -> Any:
        return real_fetch(url, transport=httpx.MockTransport(_handler), **kwargs)

    monkeypatch.setattr(sv, "safe_fetch_bounded", _fetch_with_mock_transport)

    inspection = sv.inspect_telegram_public_page("telegram")
    assert inspection.kind == "unavailable"
    assert len(seen_headers) == 1
    assert seen_headers[0].get("accept-language") == "en-US,en;q=0.9"
    assert seen_headers[0].get("accept-encoding") == "identity"


# --- 8. ALLOW_FAKE_IP_IN_DEV (TUN/Fake-IP VPN только в dev) ---


@pytest.mark.parametrize("fake_ip", ["240.0.0.207", "198.18.0.1"])
def test_fake_ip_blocked_by_default(fake_ip: str) -> None:
    from app.services.source_verification import TELEGRAM_WEB_HOSTS

    safe_http = _safe_http()
    assert safe_http.is_public_ip(fake_ip) is False

    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=TELEGRAM_WEB_HOSTS,
        dns_resolver=lambda _host, _port: [fake_ip],
        inner_backend=inner,
    )
    with pytest.raises(safe_http.SSRFBlockedError):
        backend.connect_tcp("t.me", 443)
    assert inner.tcp_calls == []


@pytest.mark.parametrize("env_name", ["production", "prod", "staging"])
@pytest.mark.parametrize("fake_ip", ["240.0.0.207", "198.18.0.1"])
def test_allow_fake_ip_in_dev_has_zero_effect_outside_dev(
    monkeypatch: pytest.MonkeyPatch, env_name: str, fake_ip: str
) -> None:
    from app.core.config import get_settings
    from app.services.source_verification import TELEGRAM_WEB_HOSTS

    monkeypatch.setenv("APP_ENV", env_name)
    monkeypatch.setenv("ALLOW_FAKE_IP_IN_DEV", "true")
    get_settings.cache_clear()

    safe_http = _safe_http()
    assert get_settings().effective_allow_fake_ip is False
    assert safe_http.is_public_ip(fake_ip) is False

    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=TELEGRAM_WEB_HOSTS,
        dns_resolver=lambda _host, _port: [fake_ip],
        inner_backend=inner,
    )
    with pytest.raises(safe_http.SSRFBlockedError):
        backend.connect_tcp("t.me", 443)
    assert inner.tcp_calls == []


@pytest.mark.parametrize("fake_ip", ["240.0.0.207", "198.18.0.1"])
def test_allow_fake_ip_in_dev_allows_only_fake_ip_ranges_in_development(
    monkeypatch: pytest.MonkeyPatch, fake_ip: str
) -> None:
    from app.core.config import get_settings
    from app.services.source_verification import TELEGRAM_WEB_HOSTS

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ALLOW_FAKE_IP_IN_DEV", "true")
    get_settings.cache_clear()

    safe_http = _safe_http()
    assert get_settings().effective_allow_fake_ip is True
    assert safe_http.is_public_ip(fake_ip) is True

    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=TELEGRAM_WEB_HOSTS,
        dns_resolver=lambda _host, _port: [fake_ip],
        inner_backend=inner,
    )
    backend.connect_tcp("t.me", 443)
    assert inner.tcp_calls == [(fake_ip, 443)]


@pytest.mark.parametrize(
    "blocked_ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "0.0.0.0",
        "255.255.255.255",
        "224.0.0.1",
        "100.64.0.1",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:240.0.0.207",
    ],
)
def test_allow_fake_ip_in_dev_still_blocks_private_and_metadata_ips(
    monkeypatch: pytest.MonkeyPatch, blocked_ip: str
) -> None:
    from app.core.config import get_settings
    from app.services.source_verification import TELEGRAM_WEB_HOSTS

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ALLOW_FAKE_IP_IN_DEV", "true")
    get_settings.cache_clear()

    safe_http = _safe_http()
    assert safe_http.is_public_ip(blocked_ip) is False

    inner = _FakeNetworkBackend()
    backend = safe_http.PinnedPublicIPNetworkBackend(
        allowed_hosts=TELEGRAM_WEB_HOSTS,
        dns_resolver=lambda _host, _port: [blocked_ip],
        inner_backend=inner,
    )
    with pytest.raises(safe_http.SSRFBlockedError):
        backend.connect_tcp("t.me", 443)
    assert inner.tcp_calls == []
