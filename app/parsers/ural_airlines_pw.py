"""Ural Airlines parser variant: page rendered by headless Chromium.

``uralairlines.ru`` fronts its site with Cloudflare, which 403s httpx
(see ``ural_airlines.py`` — the httpx parser survives for fixture tests).
This class reuses 100% of the httpx parser's extraction logic via multiple
inheritance and swaps only the transport:

  MRO: PlaywrightAirlineParser → UralAirlinesParser → AirlineParser

  - ``__init__`` / ``fetch_routes`` / ``aclose`` come from
    ``PlaywrightAirlineParser`` (Chromium transport),
  - ``_extract_routes``, ``airline_info`` and all row-level parsing come
    from ``UralAirlinesParser``.

Fixture: ``tests/fixtures/uralairlines_playwright.html`` (captured live).
"""
from __future__ import annotations

from app.core.playwright_client import PlaywrightClient
from app.models.domain import SubsidizedRoute
from app.parsers.playwright_base import PlaywrightAirlineParser
from app.parsers.ural_airlines import URAL_AIRLINES_SUBSIDIES_URL, UralAirlinesParser


class UralAirlinesPlaywrightParser(PlaywrightAirlineParser, UralAirlinesParser):
    """Ural Airlines parser fetching the Cloudflare-protected page via Playwright."""

    airline_id = "ural_airlines"
    parser_version = "0.3.0"

    async def fetch_routes(self) -> list[SubsidizedRoute]:
        client: PlaywrightClient = self.client()
        html = await client.get_html(URAL_AIRLINES_SUBSIDIES_URL)
        return self._extract_routes(html)
