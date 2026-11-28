"""Integration tests: parsers against the live airline websites.

These tests are marked as ``network`` so they can be skipped in environments
without internet access (CI, sandboxes, offline dev). They run against the
actual airline pages — if a parser regresses because an airline changed their
HTML, these tests will be the first to alert us.

To run only the fast unit tests:
    pytest -m "not network"

To run everything (default):
    pytest
"""
from __future__ import annotations

import pytest

from app.parsers import NordwindParser, UralAirlinesParser, YakutiaParser

pytestmark = pytest.mark.network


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
        async with UralAirlinesParser() as parser:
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
