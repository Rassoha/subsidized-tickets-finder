"""Base class for parsers that render pages through a real browser.

Extends ``AirlineParser``: keeps the same domain contract (``airline_info``,
``fetch_routes``) but replaces the httpx transport with
:class:`app.core.playwright_client.PlaywrightClient`. Subclasses implement
``_extract_routes(html, year)`` exactly like httpx-based parsers — only the
fetch layer differs.

The browser instance can be shared between several parsers (one Chromium
serves all protected airline sites per parse cycle).
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date

from app.core.playwright_client import PlaywrightClient, PlaywrightFetchError
from app.models.domain import SubsidizedRoute
from app.parsers.base import AirlineParser, ParserError

logger = logging.getLogger(__name__)


class PlaywrightAirlineParser(AirlineParser):
    """Airline parser whose page is rendered by headless Chromium."""

    def __init__(
        self,
        client: PlaywrightClient | None = None,
        *,
        headless: bool | None = None,
    ) -> None:
        # ``http`` stays None: the base class would otherwise create an
        # httpx client we never use. The aclose() override releases the
        # browser instead.
        self._http = None  # type: ignore[assignment]
        self._client = client
        self._owns_client = client is None
        self._headless = headless

    # ----- Transport -------------------------------------------------------

    def client(self) -> PlaywrightClient:
        """Return the shared or owned browser client (creating it lazily)."""
        if self._client is None:
            self._client = PlaywrightClient(headless=self._headless)
            self._owns_client = True
        return self._client

    async def fetch_routes(self) -> list[SubsidizedRoute]:
        html = await self.client().get_html(self._source_url())
        return self._extract_routes(html, year=date.today().year)

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
        self._client = None


def parse_or_raise(
    airline: str,
    extractor: Callable[[str, int], list[SubsidizedRoute]],
    html: str,
    year: int,
) -> list[SubsidizedRoute]:
    """Run an extractor, mapping unexpected failures to ``ParserError``.

    Small helper shared by Playwright-based parsers so that a regression in
    one section of an airline page never produces a silent empty result.
    """
    routes = extractor(html, year)
    if not routes:
        raise ParserError(
            f"{airline}: parsed 0 routes — page structure may have changed"
        )
    logger.info("%s: parsed %d routes", airline, len(routes))
    return routes


__all__ = ["PlaywrightAirlineParser", "PlaywrightFetchError", "parse_or_raise"]
