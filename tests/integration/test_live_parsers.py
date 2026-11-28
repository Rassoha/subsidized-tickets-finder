"""Integration tests: parsers against the live airline websites.

These tests are marked as ``network`` so they can be skipped in environments
without internet access (CI, sandboxes, offline dev). They run against the
actual airline pages — if a parser regresses because an airline changed their
HTML, these tests will be the first to alert us.

To run only the fast unit tests:
    pytest -m "not network"

To run everything (default):
    pytest

Transport notes (2026-11):
  - Nordwind, Yakutia: plain HTTP.
  - Ural Airlines, S7, Aeroflot: headless Chromium (Playwright), because the
    sites are Cloudflare-protected or SPA-rendered.
  - Aeroflot serves a hard IP block page to some networks (see
    ``app/parsers/aeroflot.py``); that case is reported as ``ParserError``
    and the test skips with a clear message instead of failing.
"""
from __future__ import annotations

import pytest

from app.parsers import (
    AeroflotParser,
    NordwindParser,
    S7Parser,
    UralAirlinesParser,
    UralAirlinesPlaywrightParser,
    YakutiaParser,
)
from app.parsers.base import ParserError
from app.parsers.playwright_base import PlaywrightFetchError

pytestmark = pytest.mark.network


def skip_on_block_page(exc: Exception) -> bool:
    """True when the failure is Aeroflot's IP block page (not a parser bug)."""
    text = str(exc).lower()
    return "временно ограничен" in text or "ip block" in text


class TestNordwindLive:
    @pytest.mark.asyncio
    async def test_fetch_routes_returns_non_empty_list(self) -> None:
        async with NordwindParser() as parser:
            result = await parser.parse()
        assert result.airline_id == "nordwind"
        assert result.route_count > 0
        # Sanity check: Nordwind always has at least the Kaliningrad routes.
        kaliningrad_routes = [
            r for r in result.routes if r.origin_iata == "KGD"
        ]
        assert len(kaliningrad_routes) >= 1

    @pytest.mark.asyncio
    async def test_kaliningrad_to_moscow_present(self) -> None:
        """The Kaliningrad-Moscow route is the flagship Nordwind subsidy route."""
        async with NordwindParser() as parser:
            result = await parser.parse()
        kgd_mow = [
            r
            for r in result.routes
            if r.origin_iata == "KGD" and r.destination_iata == "MOW"
        ]
        assert len(kgd_mow) == 1
        # Historically ~3800 RUB; if it changes by an order of magnitude, the
        # parser is probably misreading something.
        assert 1000 <= kgd_mow[0].max_price_rub <= 10000


class TestYakutiaLive:
    @pytest.mark.asyncio
    async def test_fetch_routes_returns_non_empty_list(self) -> None:
        async with YakutiaParser() as parser:
            result = await parser.parse()
        assert result.airline_id == "yakutia"
        assert result.route_count > 0
        # Yakutia always has Yakutsk → Moscow route.
        yks_mow = [
            r
            for r in result.routes
            if r.origin_iata == "YKS" and r.destination_iata == "MOW"
        ]
        assert len(yks_mow) >= 1


class TestUralAirlinesLive:
    @pytest.mark.asyncio
    async def test_fetch_routes_returns_non_empty_list(self) -> None:
        # Playwright transport: the httpx client gets Cloudflare 403.
        async with UralAirlinesPlaywrightParser() as parser:
            result = await parser.parse()
        assert result.airline_id == "ural_airlines"
        assert result.route_count > 0
        # Ural Airlines always has the Chita → Moscow route under Far East.
        hta_mow = [
            r
            for r in result.routes
            if r.origin_iata == "HTA" and r.destination_iata == "MOW"
        ]
        assert len(hta_mow) >= 1


class TestS7Live:
    @pytest.mark.asyncio
    async def test_fetch_routes_returns_non_empty_list(self) -> None:
        async with S7Parser() as parser:
            result = await parser.parse()
        assert result.airline_id == "s7"
        assert result.route_count > 0
        # S7 does not publish prices on the info page — routes come with
        # max_price_rub=None.
        assert all(r.max_price_rub is None for r in result.routes)

    @pytest.mark.asyncio
    async def test_dfo_and_kaliningrad_directions(self) -> None:
        async with S7Parser() as parser:
            result = await parser.parse()
        dfo = [r for r in result.routes if r.program.value == "far_east_dfo_residents"]
        kgd = [r for r in result.routes if r.program.value == "kaliningrad"]
        assert len(dfo) >= 10
        assert len(kgd) >= 1


class TestAeroflotLive:
    @pytest.mark.asyncio
    async def test_fetch_routes_returns_non_empty_list(self) -> None:
        try:
            async with AeroflotParser() as parser:
                result = await parser.parse()
        except (ParserError, PlaywrightFetchError) as exc:
            if skip_on_block_page(exc):
                pytest.skip(f"aeroflot.ru unreachable from this network: {exc}")
            raise
        assert result.airline_id == "aeroflot"
        assert result.route_count > 0
