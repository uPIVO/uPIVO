"""SSRF-защищённый HTTP-транспорт с DNS-пиннингом публичных IP, лимитами и безопасным XML."""

from __future__ import annotations

import ipaddress
import ssl
import time
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from socket import getaddrinfo
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpcore
import httpx

from app.core.config import get_settings

_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_CGNAT_NETWORK = ipaddress.IPv4Network("100.64.0.0/10")
_LIMITED_BROADCAST_IPV4 = ipaddress.IPv4Address("255.255.255.255")
_DEV_FAKE_IP_NETWORKS = (
    ipaddress.IPv4Network("240.0.0.0/4"),  # TUN Fake-IP (например, Incy / Sing-box)
    ipaddress.IPv4Network("198.18.0.0/15"),  # TUN Fake-IP (Clash / Mihomo, RFC 2544)
)
_BLOCKED_IPV6_NETWORKS = (
    ipaddress.IPv6Network("2002::/16"),  # 6to4
    ipaddress.IPv6Network("2001::/32"),  # Teredo
    ipaddress.IPv6Network("64:ff9b::/96"),  # NAT64 well-known (RFC 6052)
    ipaddress.IPv6Network("64:ff9b:1::/48"),  # NAT64 local-use (RFC 8215)
    ipaddress.IPv6Network("::ffff:0:0:0/96"),  # IPv4-translated (RFC 2765)
)


class SafeHTTPError(Exception):
    """Базовая ошибка безопасного исходящего HTTP-запроса."""


class SSRFBlockedError(SafeHTTPError):
    """Запрос заблокирован политикой SSRF (схема, хост, порт, редирект или IP)."""


class UpstreamFetchError(SafeHTTPError):
    """Внешний источник не ответил в рамках ограничений времени, размера или редиректов."""


class InvalidRssPayloadError(SafeHTTPError):
    """Ответ не является безопасной и корректной RSS/XML-лентой."""


@dataclass(frozen=True)
class SafeFetchResult:
    """Результат ограниченного безопасного HTTP-запроса."""

    status_code: int
    final_url: str
    headers: httpx.Headers
    body: bytes


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _is_ip_literal(host: str) -> bool:
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _is_dev_fake_ipv4(addr: ipaddress.IPv4Address) -> bool:
    if addr == _LIMITED_BROADCAST_IPV4:
        return False
    return any(addr in network for network in _DEV_FAKE_IP_NETWORKS)


def _is_public_ipv4(addr: ipaddress.IPv4Address, *, allow_fake_ip: bool = False) -> bool:
    if allow_fake_ip and _is_dev_fake_ipv4(addr):
        return True
    if addr in _CGNAT_NETWORK:
        return False
    return (
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


def is_public_ip(raw_ip: str, *, allow_fake_ip: bool | None = None) -> bool:
    """Возвращает True только для глобально маршрутизируемых публичных unicast IP.

    При ``ALLOW_FAKE_IP_IN_DEV=true`` в локальном dev-окружении дополнительно
    разрешает только диапазоны TUN Fake-IP (240.0.0.0/4, 198.18.0.0/15).
    """
    if not raw_ip or not isinstance(raw_ip, str):
        return False
    text = raw_ip.strip()
    if not text or "%" in text:
        return False
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return False

    effective_allow_fake_ip = (
        get_settings().effective_allow_fake_ip if allow_fake_ip is None else allow_fake_ip
    )
    if isinstance(addr, ipaddress.IPv4Address):
        return _is_public_ipv4(addr, allow_fake_ip=effective_allow_fake_ip)

    if addr.ipv4_mapped is not None:
        return _is_public_ipv4(addr.ipv4_mapped, allow_fake_ip=False)
    if addr.sixtofour is not None or addr.teredo is not None:
        return False
    for blocked in _BLOCKED_IPV6_NETWORKS:
        if addr in blocked:
            return False

    return (
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
        and not addr.is_site_local
    )


def validate_outbound_url(url: str, allowed_hosts: frozenset[str]) -> str:
    """Проверяет URL по allowlist хостов, https:443, отсутствию userinfo и спецсимволов."""
    if not url or not isinstance(url, str):
        raise SSRFBlockedError("Недопустимый адрес источника.")
    stripped = url.strip()
    if not stripped or _has_control_chars(stripped) or "\\" in stripped:
        raise SSRFBlockedError("Недопустимый адрес источника.")

    try:
        parsed = urlsplit(stripped)
        port = parsed.port
    except ValueError as exc:
        raise SSRFBlockedError("Недопустимый адрес источника.") from exc

    if parsed.scheme.lower() != "https":
        raise SSRFBlockedError("Разрешены только HTTPS-запросы к внешним источникам.")
    if parsed.username is not None or parsed.password is not None or "@" in (parsed.netloc or ""):
        raise SSRFBlockedError("Учётные данные в адресе источника запрещены.")
    if port is not None and port != 443:
        raise SSRFBlockedError("Разрешён только стандартный порт 443.")

    host = (parsed.hostname or "").lower()
    if not host or host.endswith(".") or _is_ip_literal(host):
        raise SSRFBlockedError("Обращение к указанному адресу запрещено.")

    allowed_lower = {item.lower() for item in allowed_hosts}
    if host not in allowed_lower:
        raise SSRFBlockedError("Обращение к внешнему хосту вне списка разрешённых запрещено.")

    path = parsed.path or "/"
    return urlunsplit(("https", host, path, parsed.query, ""))


def _default_dns_resolver(host: str, port: int) -> list[str]:
    infos = getaddrinfo(host, port, type=0)
    results: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            results.append(sockaddr[0])
    return results


class PinnedPublicIPNetworkBackend(httpcore.NetworkBackend):
    """Сетевой backend httpcore с проверкой allowlist, DNS и пиннингом публичного IP."""

    def __init__(
        self,
        *,
        allowed_hosts: frozenset[str],
        dns_resolver: Callable[[str, int], Sequence[str]] | None = None,
        inner_backend: httpcore.NetworkBackend | None = None,
    ) -> None:
        self._allowed_hosts = frozenset(item.lower() for item in allowed_hosts)
        self._dns_resolver = dns_resolver or _default_dns_resolver
        self._inner_backend = inner_backend or httpcore.SyncBackend()

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any | None = None,
    ) -> httpcore.NetworkStream:
        host_lower = (host or "").strip().lower()
        if (
            port != 443
            or not host_lower
            or host_lower.endswith(".")
            or _is_ip_literal(host_lower)
            or host_lower not in self._allowed_hosts
        ):
            raise SSRFBlockedError("Соединение с указанным адресом запрещено.")

        try:
            raw_ips = list(self._dns_resolver(host_lower, port))
        except Exception as exc:
            raise UpstreamFetchError("Не удалось разрешить адрес источника.") from exc

        if not raw_ips:
            raise SSRFBlockedError("Соединение с указанным адресом запрещено.")

        # Отклоняем хост целиком, если среди ответов DNS есть хотя бы один непубличный IP.
        validated_ips: list[str] = []
        seen: set[str] = set()
        for raw_ip in raw_ips:
            if not is_public_ip(raw_ip):
                raise SSRFBlockedError("Соединение с указанным адресом запрещено.")
            normalized = str(ipaddress.ip_address(raw_ip.strip()))
            if normalized not in seen:
                seen.add(normalized)
                validated_ips.append(normalized)

        last_exc: Exception | None = None
        for ip in validated_ips:
            try:
                return self._inner_backend.connect_tcp(
                    ip,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except SafeHTTPError:
                raise
            except Exception as exc:
                last_exc = exc

        raise httpcore.ConnectError("Не удалось подключиться к источнику.") from last_exc

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Any | None = None,
    ) -> httpcore.NetworkStream:
        raise SSRFBlockedError("Соединение через Unix-сокет запрещено.")

    def sleep(self, seconds: float) -> None:
        self._inner_backend.sleep(seconds)


class SafeHTTPTransport(httpx.HTTPTransport):
    """HTTPTransport с trust_env=False и DNS-пиннингом публичных IP без системных прокси."""

    def __init__(
        self,
        *,
        allowed_hosts: frozenset[str],
        dns_resolver: Callable[[str, int], Sequence[str]] | None = None,
        inner_backend: httpcore.NetworkBackend | None = None,
        proxy_url: str | None = None,
        verify: ssl.SSLContext | str | bool = True,
        http1: bool = True,
        http2: bool = False,
        limits: httpx.Limits | None = None,
    ) -> None:
        effective_limits = limits or httpx.Limits(max_connections=20, max_keepalive_connections=10)
        explicit_proxy = proxy_url.strip() if isinstance(proxy_url, str) else ""
        if explicit_proxy:
            super().__init__(
                verify=verify,
                trust_env=False,
                http1=http1,
                http2=http2,
                limits=effective_limits,
                proxy=explicit_proxy,
                retries=0,
            )
            return

        super().__init__(
            verify=verify,
            trust_env=False,
            http1=http1,
            http2=http2,
            limits=effective_limits,
            retries=0,
        )
        ssl_context = httpx.create_ssl_context(verify=verify, cert=None, trust_env=False)
        pinned_backend = PinnedPublicIPNetworkBackend(
            allowed_hosts=allowed_hosts,
            dns_resolver=dns_resolver,
            inner_backend=inner_backend,
        )
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl_context,
            max_connections=effective_limits.max_connections,
            max_keepalive_connections=effective_limits.max_keepalive_connections,
            keepalive_expiry=effective_limits.keepalive_expiry,
            http1=http1,
            http2=http2,
            retries=0,
            network_backend=pinned_backend,
        )


def _parse_content_length(raw_value: str | None) -> int | None:
    if raw_value is None:
        return None
    stripped = raw_value.strip()
    if not stripped or not stripped.isascii() or not stripped.isdigit():
        return None
    return int(stripped)


def safe_fetch_bounded(
    url: str,
    *,
    allowed_hosts: frozenset[str],
    headers: Mapping[str, str] | None = None,
    timeout_seconds: float | None = None,
    max_bytes: int | None = None,
    max_redirects: int | None = None,
    early_stop: Callable[[bytes | bytearray], bool] | None = None,
    transport: httpx.BaseTransport | None = None,
    proxy_url: str | None = None,
    chunk_size: int | None = None,
    read_body_only_on_200: bool = False,
) -> SafeFetchResult:
    """Выполняет безопасный GET с ручными редиректами, лимитами размера и дедлайном."""
    settings = get_settings()
    effective_timeout = (
        settings.source_verify_timeout_seconds if timeout_seconds is None else timeout_seconds
    )
    effective_max_bytes = settings.source_verify_max_bytes if max_bytes is None else max_bytes
    effective_max_redirects = (
        settings.source_verify_max_redirects if max_redirects is None else max_redirects
    )
    effective_proxy = (
        settings.source_verification_proxy_url.get_secret_value().strip() or None
        if proxy_url is None and transport is None
        else proxy_url
    )

    current_url = validate_outbound_url(url, allowed_hosts)
    deadline = time.monotonic() + effective_timeout

    owns_transport = transport is None
    active_transport = (
        SafeHTTPTransport(allowed_hosts=allowed_hosts, proxy_url=effective_proxy)
        if transport is None
        else transport
    )
    client = httpx.Client(
        transport=active_transport,
        follow_redirects=False,
        trust_env=False,
        timeout=effective_timeout,
    )
    request_headers = dict(headers) if headers else {}
    if not any(key.lower() == "accept-encoding" for key in request_headers):
        # Запрещаем автоматическую распаковку gzip/br для защиты от decompression bomb.
        request_headers["Accept-Encoding"] = "identity"

    try:
        for redirect_count in range(effective_max_redirects + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UpstreamFetchError("Превышено время ожидания ответа источника.")

            try:
                with client.stream(
                    "GET",
                    current_url,
                    headers=request_headers,
                    timeout=remaining,
                ) as response:
                    if response.status_code in _REDIRECT_STATUSES:
                        location = response.headers.get("location", "").strip()
                        if not location:
                            raise UpstreamFetchError("Некорректное перенаправление от источника.")
                        if redirect_count >= effective_max_redirects:
                            raise UpstreamFetchError(
                                "Превышено допустимое число перенаправлений."
                            )
                        next_url = urljoin(current_url, location)
                        current_url = validate_outbound_url(next_url, allowed_hosts)
                        continue

                    if read_body_only_on_200 and response.status_code != 200:
                        return SafeFetchResult(
                            status_code=response.status_code,
                            final_url=current_url,
                            headers=response.headers,
                            body=b"",
                        )

                    content_length = _parse_content_length(response.headers.get("content-length"))
                    if content_length is not None and content_length > effective_max_bytes:
                        raise UpstreamFetchError("Ответ источника превышает допустимый размер.")

                    buffer = bytearray()
                    for chunk in response.iter_bytes(chunk_size=chunk_size):
                        if time.monotonic() > deadline:
                            raise UpstreamFetchError(
                                "Превышено время ожидания ответа источника."
                            )
                        if not chunk:
                            continue
                        if len(buffer) + len(chunk) > effective_max_bytes:
                            raise UpstreamFetchError(
                                "Ответ источника превышает допустимый размер."
                            )
                        buffer.extend(chunk)
                        if early_stop is not None and early_stop(buffer):
                            break

                    return SafeFetchResult(
                        status_code=response.status_code,
                        final_url=current_url,
                        headers=response.headers,
                        body=bytes(buffer),
                    )
            except SafeHTTPError:
                raise
            except (httpx.HTTPError, OSError, ssl.SSLError) as exc:
                raise UpstreamFetchError("Не удалось получить ответ от источника.") from exc

        raise UpstreamFetchError("Превышено допустимое число перенаправлений.")
    finally:
        if owns_transport:
            client.close()


def _forbid_xml_construct(*_args: Any, **_kwargs: Any) -> Any:
    raise InvalidRssPayloadError("Запрещённые конструкции в XML-ответе источника.")


_NS_SEPARATOR = "\x01"


def _expand_ns_tag(name: str) -> str:
    if _NS_SEPARATOR in name:
        uri, local = name.split(_NS_SEPARATOR, 1)
        return f"{{{uri}}}{local}"
    return name


def parse_safe_xml(payload: bytes) -> ET.Element:
    """Разбирает RSS/XML через Expat с полным запретом DTD/ENTITY и проверкой корня <rss>."""
    if not payload or not payload.strip():
        raise InvalidRssPayloadError("Пустой ответ вместо ленты RSS.")

    builder = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator=_NS_SEPARATOR)
    parser.StartDoctypeDeclHandler = _forbid_xml_construct
    parser.EntityDeclHandler = _forbid_xml_construct
    parser.UnparsedEntityDeclHandler = _forbid_xml_construct
    parser.ExternalEntityRefHandler = _forbid_xml_construct
    parser.NotationDeclHandler = _forbid_xml_construct
    parser.ElementDeclHandler = _forbid_xml_construct
    parser.AttlistDeclHandler = _forbid_xml_construct

    parser.StartElementHandler = lambda name, attrs: builder.start(
        _expand_ns_tag(name),
        {_expand_ns_tag(k): v for k, v in attrs.items()},
    )
    parser.EndElementHandler = lambda name: builder.end(_expand_ns_tag(name))
    parser.CharacterDataHandler = builder.data

    try:
        parser.Parse(payload, True)
        root = builder.close()
    except InvalidRssPayloadError:
        raise
    except (expat.ExpatError, ET.ParseError, ValueError) as exc:
        raise InvalidRssPayloadError("Некорректный формат RSS/XML.") from exc

    if root.tag != "rss" or root.find("channel") is None:
        raise InvalidRssPayloadError("Ответ не является корректной лентой RSS.")
    return root
