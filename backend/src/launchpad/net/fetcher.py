"""Fetches public documentation pages: guarded, bounded, and with every redirect re-checked."""

from __future__ import annotations

import asyncio
import hashlib
import ssl
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx

from .extract import Page, extract
from .url_guard import BlockedUrl, UrlGuard

USER_AGENT = "OAuthLaunchpad/1.0 (documentation research)"
# Many documentation hosts serve clean Markdown when asked for it.
ACCEPT = "text/markdown, text/html;q=0.9, application/json;q=0.8, text/plain;q=0.7"
MAX_BYTES = 4_000_000
MAX_REDIRECTS = 5
_TEXTUAL = ("text/", "application/json", "application/xhtml", "application/xml", "+json", "+xml")
_REDIRECTS = {301, 302, 303, 307, 308}


class FetchError(Exception):
    """A page could not be read. `reason` is safe to show to a user and to an agent."""

    def __init__(self, reason: str, *, status: int | None = None, retryable: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.retryable = retryable


@dataclass(frozen=True)
class Fetched:
    requested_url: str
    final_url: str
    status: int
    content_type: str
    page: Page
    retrieved_at: datetime
    content_hash: str
    via: str = "direct"


class PageReader(Protocol):
    """Fallback for pages a plain request cannot read, such as script-rendered docs."""

    async def read(self, url: str) -> tuple[str, str] | None:
        """(title, text), or None when this reader cannot help."""
        ...


class _PinnedBackend(httpcore.AsyncNetworkBackend):
    """Connects to the addresses the guard approved instead of resolving the name again."""

    def __init__(self) -> None:
        self._inner = httpcore.AnyIOBackend()
        self.pins: dict[str, tuple[str, ...]] = {}

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - signature set by httpcore
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = self.pins.get(host)
        if not addresses:
            raise httpcore.ConnectError(f"{host} was not approved")
        last: Exception | None = None
        for address in addresses[:3]:
            try:
                return await self._inner.connect_tcp(
                    address, port, timeout, local_address, socket_options
                )
            except httpcore.ConnectError as exc:
                last = exc
        raise last or httpcore.ConnectError("no address")

    async def connect_unix_socket(self, *args: Any, **kwargs: Any) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class PinnedTransport(httpx.AsyncHTTPTransport):
    def __init__(self) -> None:
        super().__init__(retries=0)
        self.backend = _PinnedBackend()
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl.create_default_context(),
            max_connections=20,
            network_backend=self.backend,
        )


class Fetcher:
    def __init__(
        self,
        guard: UrlGuard,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        proxy: str | None = None,
        reader: PageReader | None = None,
        per_host: int = 2,
    ) -> None:
        self._guard = guard
        self._pins = transport if isinstance(transport, PinnedTransport) else None
        self._client = httpx.AsyncClient(
            transport=transport,
            proxy=proxy,
            trust_env=False,
            verify=ssl.create_default_context(),
            follow_redirects=False,
            timeout=httpx.Timeout(20.0, connect=8.0),
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        )
        self._reader = reader
        self._slots: dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(per_host))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _send(
        self, method: str, url: str, *, headers: dict[str, str], data: dict[str, str] | None
    ) -> tuple[httpx.Response, bytes]:
        """One hop, no redirects, body capped while streaming."""
        target = await self._guard.check(url)
        if self._pins is not None:
            self._pins.backend.pins[target.host] = target.addresses
        async with (
            self._slots[target.host],
            self._client.stream(method, target.url, headers=headers, data=data) as response,
        ):
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise FetchError("page is larger than 4 MB")
            return response, bytes(body)

    async def request(
        self,
        url: str,
        *,
        method: str = "GET",
        accept: str = ACCEPT,
        data: dict[str, str] | None = None,
        follow: bool = True,
    ) -> tuple[httpx.Response, bytes, str]:
        """Guarded request. Returns the response, its body and the final URL."""
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            try:
                response, body = await self._send(
                    method, current, headers={"Accept": accept}, data=data
                )
            except BlockedUrl as exc:
                raise FetchError(f"blocked: {exc}") from exc
            except httpx.ProxyError as exc:
                raise FetchError(f"network policy refused {urlsplit(current).hostname}") from exc
            except httpx.TimeoutException as exc:
                raise FetchError("timed out", retryable=True) from exc
            except httpx.HTTPError as exc:
                raise FetchError("could not connect", retryable=True) from exc
            location = response.headers.get("location")
            if follow and response.status_code in _REDIRECTS and location:
                current = urljoin(current, location)
                continue
            return response, body, current
        raise FetchError("too many redirects")

    async def fetch(self, url: str) -> Fetched:
        """Read a page as text, falling back to the reader when the direct result is unusable."""
        reason: FetchError
        try:
            fetched = await self._direct(url)
            if not fetched.page.looks_empty:
                return fetched
            reason = FetchError("the page needs JavaScript to show its content")
        except FetchError as exc:
            # A blocked URL stays blocked; the reader must not become a way around the guard.
            if exc.reason.startswith("blocked:") or exc.status in {404, 410}:
                raise
            reason = exc
        if self._reader is not None:
            result = await self._reader.read((await self._guard.check(url)).url)
            if result is not None:
                title, text = result
                return Fetched(
                    requested_url=url,
                    final_url=url,
                    status=200,
                    content_type="text/plain",
                    page=Page(title=title, text=text, links=(), updated=None),
                    retrieved_at=datetime.now(UTC),
                    content_hash=_digest(text),
                    via="reader",
                )
        raise reason

    async def _direct(self, url: str) -> Fetched:
        response, body, final = await self.request(url)
        if response.status_code >= 400:
            raise FetchError(
                f"HTTP {response.status_code}",
                status=response.status_code,
                retryable=response.status_code in {429, 500, 502, 503, 504},
            )
        content_type = response.headers.get("content-type", "").lower()
        if content_type and not any(t in content_type for t in _TEXTUAL):
            raise FetchError(f"unsupported content type {content_type.split(';')[0]}")
        text = body.decode(response.encoding or "utf-8", errors="replace")
        page = extract(text, content_type=content_type, url=final)
        return Fetched(
            requested_url=url,
            final_url=final,
            status=response.status_code,
            content_type=content_type,
            page=page,
            retrieved_at=datetime.now(UTC),
            content_hash=_digest(page.text),
        )


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
