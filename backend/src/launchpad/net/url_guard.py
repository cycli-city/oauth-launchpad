"""SSRF protection for URLs that come from a user, a search result or a web page."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

Resolver = Callable[[str], Awaitable[list[str]]]

MAX_URL_LENGTH = 2048
_BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".intranet",
    ".lan",
    ".home",
    ".corp",
    ".test",
    ".example",
    ".invalid",
    ".onion",
    ".arpa",
)
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_IPV4_LIKE = re.compile(r"^(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+))*$")


class BlockedUrl(ValueError):
    """The URL is not one we are willing to request."""


@dataclass(frozen=True)
class SafeTarget:
    url: str
    host: str
    # Addresses that passed the check. The transport connects to one of these, so a second DNS
    # answer cannot swap in a private address after validation.
    addresses: tuple[str, ...]


async def system_resolver(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if embedded is not None:
            return is_public_address(str(embedded))
        # NAT64 can reach IPv4 space through an address that looks global.
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            return False
    return ip.is_global and not ip.is_multicast


def normalize_url(raw: str) -> str:
    """Syntax-level checks. Returns an https URL without credentials or fragment."""
    raw = raw.strip()
    if len(raw) > MAX_URL_LENGTH or any(ord(c) < 33 for c in raw) or "\\" in raw:
        raise BlockedUrl("malformed URL")
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise BlockedUrl("malformed URL") from exc
    if parts.scheme not in {"http", "https"}:
        raise BlockedUrl(f"scheme {parts.scheme!r} is not allowed")
    if parts.username is not None or parts.password is not None:
        raise BlockedUrl("URLs with credentials are not allowed")
    if port not in {None, 80, 443}:
        raise BlockedUrl("only standard web ports are allowed")
    host = check_hostname(parts.hostname or "")
    return urlunsplit(("https", host, parts.path or "/", parts.query, ""))


def check_hostname(host: str) -> str:
    host = host.lower().rstrip(".")
    if not host:
        raise BlockedUrl("missing hostname")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise BlockedUrl("IP addresses are not allowed; use a hostname")
    # Catches 2130706433, 0x7f.1 and 127.1, which some resolvers read as addresses.
    if _IPV4_LIKE.match(host):
        raise BlockedUrl("numeric hosts are not allowed")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise BlockedUrl("invalid hostname") from exc
    labels = host.split(".")
    if len(labels) < 2 or not all(_LABEL.match(label) for label in labels):
        raise BlockedUrl("not a public hostname")
    if host == "localhost" or host.endswith(_BLOCKED_SUFFIXES):
        raise BlockedUrl("internal hostnames are not allowed")
    return host


class UrlGuard:
    """Validates a URL and resolves it to public addresses only.

    With `trust_proxy`, an egress proxy does the DNS lookup, so there is nothing to resolve or pin
    here and the proxy's own policy is the last line of defence. Hostname checks still apply.
    """

    def __init__(self, resolver: Resolver = system_resolver, *, trust_proxy: bool = False) -> None:
        self._resolve = resolver
        self._trust_proxy = trust_proxy

    async def check(self, raw: str) -> SafeTarget:
        url = normalize_url(raw)
        host = urlsplit(url).hostname or ""
        if self._trust_proxy:
            return SafeTarget(url=url, host=host, addresses=())
        try:
            addresses = await self._resolve(host)
        except OSError as exc:
            raise BlockedUrl(f"{host} does not resolve") from exc
        if not addresses:
            raise BlockedUrl(f"{host} does not resolve")
        # One private answer among public ones is how rebinding attacks look. Refuse the lot.
        if not all(is_public_address(a) for a in addresses):
            raise BlockedUrl(f"{host} resolves to a non-public address")
        return SafeTarget(url=url, host=host, addresses=tuple(addresses))
