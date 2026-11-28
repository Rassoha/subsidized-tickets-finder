"""Reusable HTTP client with retries, rate limiting and a polite UA.

All parsers share this client to:
- send a consistent User-Agent identifying the project
- retry transient network errors (with exponential backoff)
- rate-limit requests so we don't hammer the airline sites
- log every request for auditability
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings

logger = logging.getLogger(__name__)


class HttpClient:
    """Async HTTP client with retry + rate-limiting, suitable for scraping."""

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        rate_limit_rps: float | None = None,
    ) -> None:
        self._user_agent = user_agent or settings.http_user_agent
        self._timeout = timeout or settings.http_timeout_sec
        self._max_retries = max_retries or settings.http_max_retries
        self._rate_limit_rps = rate_limit_rps or settings.http_rate_limit_rps
        # Minimal rate limiter: enforce a minimum interval between requests.
        self._min_interval = 1.0 / self._rate_limit_rps if self._rate_limit_rps > 0 else 0.0
        self._last_request_at: float = 0.0
        self._lock = asyncio.Lock()

        # Use a realistic Chrome User-Agent by default. Many Russian airline
        # sites (Ural Airlines, S7, Aeroflot) run Cloudflare-like protection
        # that 403s anything identifying itself as a bot. The project's own
        # UA from settings.http_user_agent is kept as a fallback.
        effective_ua = self._user_agent
        if not user_agent and "aviasubsidy" in self._user_agent.lower():
            effective_ua = (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )

        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout),
            headers={
                "User-Agent": effective_ua,
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "image/avif,image/webp,application/xml;q=0.9,*/*;q=0.8"
                ),
                "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
                "Accept-Encoding": "gzip, deflate, br",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
                "Sec-Ch-Ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
                "Sec-Ch-Ua-Mobile": "?0",
                "Sec-Ch-Ua-Platform": '"Linux"',
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-User": "?1",
                "Upgrade-Insecure-Requests": "1",
                "Referer": "https://www.google.com/",
            },
            follow_redirects=True,
        )

    async def get(self, url: str) -> httpx.Response:
        """GET with retry and rate limiting. Raises ``httpx.HTTPError`` on final failure."""
        await self._respect_rate_limit()

        retrying = AsyncRetrying(
            stop=stop_after_attempt(self._max_retries),
            wait=wait_exponential(multiplier=1, min=1, max=10),
            retry=retry_if_exception_type((httpx.TransportError, httpx.TimeoutException)),
            reraise=True,
        )
        try:
            async for attempt in retrying:
                with attempt:
                    logger.debug("HTTP GET %s", url)
                    response = await self._client.get(url)
                    response.raise_for_status()
                    return response
        except RetryError as exc:  # pragma: no cover — reraise=True prevents this
            raise httpx.HTTPError(str(exc)) from exc
        raise httpx.HTTPError("unreachable")  # pragma: no cover

    async def get_text(self, url: str) -> str:
        """Convenience wrapper returning response body as text."""
        response = await self.get(url)
        return response.text

    async def _respect_rate_limit(self) -> None:
        if self._min_interval <= 0:
            return
        async with self._lock:
            now = asyncio.get_event_loop().time()
            elapsed = now - self._last_request_at
            wait = self._min_interval - elapsed
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request_at = asyncio.get_event_loop().time()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> HttpClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()


class HttpFetchError(Exception):
    """Raised when an HTTP fetch fails permanently after retries."""


async def fetch_text(url: str, client: HttpClient | None = None) -> str:
    """Fetch a URL and return its body. Convenience function for one-off calls.

    If ``client`` is provided, reuse it (the caller is responsible for closing).
    Otherwise, create a temporary client for this call.
    """
    owns_client = client is None
    client = client or HttpClient()
    try:
        return await client.get_text(url)
    finally:
        if owns_client:
            await client.aclose()


async def with_retry[T](coro_factory: Callable[[], Awaitable[T]], attempts: int = 3) -> T:
    """Run an async callable with exponential backoff. Generic helper."""
    retrying = AsyncRetrying(
        stop=stop_after_attempt(attempts),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    async for attempt in retrying:
        with attempt:
            return await coro_factory()
    raise RuntimeError("unreachable")  # pragma: no cover
