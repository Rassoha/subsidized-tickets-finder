"""Headless-browser client for airline sites behind anti-bot protection.

Airlines such as Ural Airlines, S7 and Aeroflot front their websites with
Cloudflare, which returns ``403 Forbidden`` to plain HTTP clients (httpx).
A real browser engine passes the initial JS challenge, so we drive headless
Chromium through Playwright and hand the rendered HTML to the parsers.

Design notes:

  - The client is a lazy context manager: Chromium starts on first use and is
    torn down in ``aclose()``. One browser serves many page loads (all
    ``PlaywrightAirlineParser`` instances can share it).
  - After ``goto`` we poll the document title: Cloudflare's interstitial page
    is titled "Just a moment..." / "Проверка браузера". We wait until the
    title changes or the challenge timeout expires — the same trick the
    manual browser experience uses.
  - A realistic browser fingerprint (Chrome UA, ru-RU locale, Moscow
    timezone, desktop viewport) is applied to the context, not the page.
"""
from __future__ import annotations

import asyncio
import logging
from urllib.parse import urlparse

from playwright.async_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from app.core.config import settings

logger = logging.getLogger(__name__)

#: Titles that indicate an anti-bot interstitial is still on screen.
_CHALLENGE_TITLE_MARKERS = (
    "just a moment",
    "проверка браузера",
    "attention required",
    "checking your browser",
    "доступ ограничен",
)

#: Body-text markers of anti-bot interstitials (aeroflot.ru serves its JS
#: challenge with an *empty* title, so the body must be checked too).
_CHALLENGE_BODY_MARKERS = (
    "проверка вашего веб-браузера",
    "дождитесь загрузки страницы",
    "just a moment",
    "checking your browser before accessing",
)


class PlaywrightFetchError(Exception):
    """Raised when a page cannot be rendered through the browser."""


class PlaywrightClient:
    """Async context manager wrapping a single Chromium browser instance."""

    def __init__(
        self,
        *,
        headless: bool | None = None,
        timeout_sec: float | None = None,
        challenge_wait_sec: float | None = None,
        viewport: tuple[int, int] = (1440, 900),
        user_agent: str | None = None,
    ) -> None:
        self._headless = headless if headless is not None else True
        self._timeout_ms = (timeout_sec or settings.http_timeout_sec) * 1000
        self._challenge_wait_sec = challenge_wait_sec or 30.0
        self._viewport = viewport
        self._user_agent = user_agent or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        self._playwright = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._lock = asyncio.Lock()

    # ----- Lifecycle -------------------------------------------------------

    async def _ensure_started(self) -> BrowserContext:
        """Start Chromium on first use; reuse the context afterwards."""
        async with self._lock:
            if self._context is not None:
                return self._context
            logger.info("Starting headless Chromium (headless=%s)", self._headless)
            self._playwright = await async_playwright().start()
            try:
                self._browser = await self._playwright.chromium.launch(
                    headless=self._headless,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-first-run",
                        "--no-default-browser-check",
                    ],
                )
                self._context = await self._browser.new_context(
                    user_agent=self._user_agent,
                    locale="ru-RU",
                    timezone_id="Europe/Moscow",
                    viewport={"width": self._viewport[0], "height": self._viewport[1]},
                )
            except PlaywrightError:
                await self.aclose()
                raise
            return self._context

    async def aclose(self) -> None:
        """Tear down context, browser and the Playwright driver."""
        for closer in (self._context, self._browser):
            if closer is not None:
                try:
                    await closer.close()
                except PlaywrightError:  # pragma: no cover — teardown best effort
                    pass
        self._context = None
        self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except PlaywrightError:  # pragma: no cover
                pass
            self._playwright = None

    async def __aenter__(self) -> PlaywrightClient:
        await self._ensure_started()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    # ----- Fetching --------------------------------------------------------

    async def get_html(
        self,
        url: str,
        *,
        wait_for_text: str | None = None,
        settle_sec: float = 1.0,
    ) -> str:
        """Open ``url`` in a fresh page and return the rendered HTML.

        Waits out the anti-bot challenge if one appears. ``wait_for_text``
        additionally waits until the given text appears in the page body —
        required for SPA pages whose content loads via XHR after the shell
        renders. Raises ``PlaywrightFetchError`` on navigation failures,
        HTTP errors signaled by the page (non-2xx responses) or an
        unresolved challenge / wait timeout.
        """
        context = await self._ensure_started()
        page = await context.new_page()
        try:
            response = await page.goto(
                url, wait_until="domcontentloaded", timeout=self._timeout_ms
            )
            status = response.status if response else 0
            # Anti-bot interstitials often arrive as 403/503 — give the
            # challenge a chance to resolve before failing. The marker may
            # live in the tab title OR the body (aeroflot.ru uses an empty
            # title).
            if status and status >= 400:
                snippet = await self._body_snippet(page)
                challenged = any(
                    m in snippet
                    for m in (*_CHALLENGE_TITLE_MARKERS, *_CHALLENGE_BODY_MARKERS)
                ) or any(
                    m in (await page.title()).strip().lower()
                    for m in _CHALLENGE_TITLE_MARKERS
                )
                if not challenged:
                    raise PlaywrightFetchError(f"{url} → HTTP {status}: {snippet[:200]}")
                logger.info("%s → HTTP %s with challenge, waiting it out", url, status)
            await self._wait_out_challenge(page, url)
            await self._wait_for_content(page, url, wait_for_text, settle_sec)
            html = await page.content()
            logger.info("Fetched %s (%d bytes) via headless browser", url, len(html))
            return html
        except PlaywrightTimeoutError as exc:
            raise PlaywrightFetchError(f"{url} → timeout: {exc}") from exc
        except PlaywrightFetchError:
            raise
        except PlaywrightError as exc:
            raise PlaywrightFetchError(f"{url} → browser error: {exc}") from exc
        finally:
            await page.close()

    @staticmethod
    async def _body_snippet(page) -> str:  # noqa: ANN001
        """Whitespace-collapsed page body text for marker checks."""
        try:
            return " ".join((await page.inner_text("body")).split()).lower()
        except PlaywrightError:  # e.g. cross-origin frame quirks
            return ""

    async def _wait_out_challenge(self, page, url: str) -> None:  # noqa: ANN001
        """Poll the tab title/body until the anti-bot interstitial is gone."""
        deadline = asyncio.get_event_loop().time() + self._challenge_wait_sec
        while True:
            title = (await page.title()).strip().lower()
            body = await self._body_snippet(page)
            still_challenged = (
                any(m in title for m in _CHALLENGE_TITLE_MARKERS)
                or any(m in body[:500] for m in _CHALLENGE_BODY_MARKERS)
            )
            if not still_challenged:
                return
            if asyncio.get_event_loop().time() >= deadline:
                raise PlaywrightFetchError(
                    f"{url} → anti-bot challenge not resolved "
                    f"within {self._challenge_wait_sec:.0f}s (title: {title!r})"
                )
            logger.debug("Waiting out anti-bot challenge on %s", url)
            await asyncio.sleep(1.5)

    async def _wait_for_content(  # noqa: ANN001, ANN201
        self, page, url: str, wait_for_text: str | None, settle_sec: float
    ) -> None:
        """Wait for SPA content (text XHR-loaded) or a fixed settle period."""
        await asyncio.sleep(settle_sec)
        if not wait_for_text:
            return
        deadline = asyncio.get_event_loop().time() + self._challenge_wait_sec
        while True:
            body_text = (await page.content()).lower()
            if wait_for_text.lower() in body_text:
                return
            if asyncio.get_event_loop().time() >= deadline:
                raise PlaywrightFetchError(
                    f"{url} → expected text {wait_for_text!r} not rendered "
                    f"within {self._challenge_wait_sec:.0f}s"
                )
            await asyncio.sleep(1.5)

    @staticmethod
    def host(url: str) -> str:
        """Convenience accessor mirroring ``HttpClient`` helpers."""
        return urlparse(url).netloc
