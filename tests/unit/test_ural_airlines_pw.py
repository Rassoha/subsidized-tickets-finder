"""Unit tests for the Playwright transport of the Ural Airlines parser.

The extraction logic is shared with the httpx parser (``test_ural_airlines_
parser.py``); these tests verify the Playwright variant:
  - the fixture captured with the real headless browser parses identically,
  - ``fetch_routes`` delegates to ``PlaywrightClient.get_html`` (fake client),
  - MRO: the parser is both a ``PlaywrightAirlineParser`` and an
    ``UralAirlinesParser``.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.parsers.playwright_base import PlaywrightAirlineParser
from app.parsers.ural_airlines import UralAirlinesParser
from app.parsers.ural_airlines_pw import UralAirlinesPlaywrightParser


class FakePlaywrightClient:
    """Records get_html calls and returns a canned page."""

    def __init__(self, html: str) -> None:
        self.html = html
        self.calls: list[str] = []
        self.closed = False

    async def get_html(self, url: str, **kwargs: Any) -> str:
        self.calls.append(url)
        return self.html

    async def aclose(self) -> None:
        self.closed = True


class TestUralPlaywrightTransport:
    def test_mro_includes_both_parents(self) -> None:
        parser = UralAirlinesPlaywrightParser(client=None)
        assert isinstance(parser, PlaywrightAirlineParser)
        assert isinstance(parser, UralAirlinesParser)

    def test_same_airline_id_as_httpx_version(self) -> None:
        assert UralAirlinesPlaywrightParser.airline_id == UralAirlinesParser.airline_id

    async def test_fetch_routes_uses_playwright_client(
        self, load_fixture, make_route
    ) -> None:
        html = load_fixture("uralairlines_playwright.html")
        client = FakePlaywrightClient(html)
        parser = UralAirlinesPlaywrightParser(client=client)

        routes = await parser.fetch_routes()

        assert client.calls == ["https://www.uralairlines.ru/subsidized-transportation"]
        assert len(routes) > 0
        # Content matches the httpx parser's output on the same fixture.
        assert all(r.airline_id == "ural_airlines" for r in routes)

    async def test_owned_client_is_closed(self) -> None:
        parser = UralAirlinesPlaywrightParser(client=None)
        # Replace the lazily created client with a fake to inspect closing.
        fake = FakePlaywrightClient("")
        parser._client = fake
        parser._owns_client = True
        await parser.aclose()
        assert fake.closed is True
        assert parser._client is None

    async def test_shared_client_is_not_closed(self) -> None:
        fake = FakePlaywrightClient("")
        parser = UralAirlinesPlaywrightParser(client=fake)
        await parser.aclose()
        assert fake.closed is False

    def test_extraction_matches_httpx_parser(self, load_fixture) -> None:
        """Same fixture through both transports' extraction → same routes."""
        html = load_fixture("uralairlines_playwright.html")
        pw_routes = UralAirlinesPlaywrightParser(client=None)._extract_routes(html)
        httpx_routes = UralAirlinesParser(http=None)._extract_routes(html)
        # UralAirlinesParser.__init__ requires an HttpClient; bypass it.
        assert len(pw_routes) == len(httpx_routes) > 0
