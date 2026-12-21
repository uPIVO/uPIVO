"""Извлечение реального IP клиента с учётом TRUSTED_PROXY_CIDRS (защита от спуфинга XFF)."""

from __future__ import annotations

from collections.abc import Sequence
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address
from typing import Any

IPAddress = IPv4Address | IPv6Address
IPNetwork = IPv4Network | IPv6Network


def _parse_ip(raw: str | None) -> IPAddress | None:
    if not raw:
        return None
    text = raw.strip()
    if not text or "%" in text:
        return None
    try:
        return ip_address(text)
    except ValueError:
        return None


def _is_trusted(addr: IPAddress, trusted_proxy_cidrs: Sequence[IPNetwork]) -> bool:
    for network in trusted_proxy_cidrs:
        if addr in network:
            return True
        if isinstance(addr, IPv6Address) and addr.ipv4_mapped is not None:
            if addr.ipv4_mapped in network:
                return True
    return False


def _get_header_values(headers: Any, name: str) -> list[str]:
    if headers is None:
        return []
    getlist = getattr(headers, "getlist", None)
    if callable(getlist):
        raw_values = getlist(name)
        return [value for value in raw_values if isinstance(value, str) and value.strip()]
    single = headers.get(name)
    if isinstance(single, str) and single.strip():
        return [single]
    return []


def extract_client_ip(request: Any, trusted_proxy_cidrs: Sequence[IPNetwork]) -> str:
    """Возвращает IP клиента, доверяя заголовкам прокси только от доверенных CIDR.

    При непустом `trusted_proxy_cidrs` и совпадении peer IP с одним из CIDR
    разбирает все заголовки `X-Forwarded-For` справа налево и возвращает первый
    недоверенный хоп.
    """
    client = getattr(request, "client", None)
    peer_raw = getattr(client, "host", None)
    peer_str = peer_raw.strip() if isinstance(peer_raw, str) else ""
    if not peer_str:
        return "unknown"

    if not trusted_proxy_cidrs:
        return peer_str

    peer_ip = _parse_ip(peer_str)
    if peer_ip is None or not _is_trusted(peer_ip, trusted_proxy_cidrs):
        return peer_str

    headers = getattr(request, "headers", None)
    xff_values = _get_header_values(headers, "x-forwarded-for")
    if xff_values:
        parts = [
            part.strip()
            for header_value in xff_values
            for part in header_value.split(",")
            if part.strip()
        ]
        last_valid: IPAddress | None = None
        for candidate in reversed(parts):
            addr = _parse_ip(candidate)
            if addr is None:
                return str(last_valid) if last_valid is not None else peer_str
            last_valid = addr
            if not _is_trusted(addr, trusted_proxy_cidrs):
                return str(addr)
        if last_valid is not None:
            return str(last_valid)

    x_real_ip = headers.get("x-real-ip") if headers is not None else None
    if isinstance(x_real_ip, str):
        real_addr = _parse_ip(x_real_ip)
        if real_addr is not None:
            return str(real_addr)

    return peer_str
