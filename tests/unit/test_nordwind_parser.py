"""Unit tests for NordwindParser."""
from __future__ import annotations

from datetime import date

import pytest

from app.models.domain import EligibilityCategory, Program
from app.parsers import NordwindParser
from app.parsers.base import ParserError


@pytest.fixture
def parser() -> NordwindParser:
    return NordwindParser()


@pytest.fixture
def html(load_fixture) -> str:
    return load_fixture("nordwind_subsidies.html")


class TestAirlineInfo:
    def test_basic_metadata(self, parser: NordwindParser) -> None:
        info = parser.airline_info()
        assert info.id == "nordwind"
        assert info.name == "Nordwind Airlines"
        assert info.iata == "N4"
        assert info.icao == "NWS"
        assert "nordwindairlines.ru" in str(info.subsidies_page_url)

    def test_booking_pattern_present(self, parser: NordwindParser) -> None:
        info = parser.airline_info()
        assert info.booking_url_pattern is not None
        assert "{origin}" in info.booking_url_pattern
        assert "{destination}" in info.booking_url_pattern


class TestExtractRoutes:
    def test_returns_non_empty_list(self, parser: NordwindParser, html: str) -> None:
        routes = parser._extract_routes(html, year=2026)
        assert len(routes) > 0

    def test_total_route_count_matches_fixture(
        self, parser: NordwindParser, html: str
    ) -> None:
        """The fixture has 2 Kaliningrad + 6 regional routes = 8."""
        routes = parser._extract_routes(html, year=2026)
        assert len(routes) == 8

    def test_kaliningrad_routes_tagged_correctly(
        self, parser: NordwindParser, html: str
    ) -> None:
        routes = parser._extract_routes(html, year=2026)
        kaliningrad = [r for r in routes if r.program is Program.KALININGRAD]
        assert len(kaliningrad) == 2
        for route in kaliningrad:
            assert EligibilityCategory.KALININGRAD_RESIDENTS in route.eligibility
            assert EligibilityCategory.KALININGRAD_STUDENTS in route.eligibility

    def test_regional_routes_tagged_all_rf_citizens(
        self, parser: NordwindParser, html: str
    ) -> None:
        routes = parser._extract_routes(html, year=2026)
        regional = [r for r in routes if r.program is Program.REGIONAL]
        assert len(regional) == 6
        for route in regional:
            assert EligibilityCategory.ALL_RF_CITIZENS in route.eligibility

    def test_kaliningrad_to_moscow_price(self, parser: NordwindParser, html: str) -> None:
        routes = parser._extract_routes(html, year=2026)
        kgd_mow = next(
            r
            for r in routes
            if r.origin_iata == "KGD" and r.destination_iata == "MOW"
        )
        assert kgd_mow.max_price_rub == 3800

    def test_kaliningrad_to_spb_price(self, parser: NordwindParser, html: str) -> None:
        routes = parser._extract_routes(html, year=2026)
        kgd_led = next(
            r
            for r in routes
            if r.origin_iata == "KGD" and r.destination_iata == "LED"
        )
        assert kgd_led.max_price_rub == 3500

    def test_regional_route_prices_parsed(
        self, parser: NordwindParser, html: str
    ) -> None:
        routes = parser._extract_routes(html, year=2026)
        by_pair = {(r.origin_iata, r.destination_iata): r for r in routes}
        assert by_pair[("ASF", "KZN")].max_price_rub == 12000
        assert by_pair[("BAX", "KZN")].max_price_rub == 16000
        assert by_pair[("KZN", "VOG")].max_price_rub == 9000
        assert by_pair[("AER", "MQF")].max_price_rub == 13000
        assert by_pair[("AER", "TOF")].max_price_rub == 18000

    def test_season_periods_parsed_correctly(
        self, parser: NordwindParser, html: str
    ) -> None:
        routes = parser._extract_routes(html, year=2026)
        # Kaliningrad routes use Russian textual form: "с 1 января по 30 ноября"
        kgd_mow = next(
            r
            for r in routes
            if r.origin_iata == "KGD" and r.destination_iata == "MOW"
        )
        assert len(kgd_mow.season_periods) == 1
        assert kgd_mow.season_periods[0].start == date(2026, 1, 1)
        assert kgd_mow.season_periods[0].end == date(2026, 11, 30)

        # Astrakhan — Kazan has two numeric periods: 01.01-30.04 and 01.10-25.10.
        asf_kzn = next(
            r
            for r in routes
            if r.origin_iata == "ASF" and r.destination_iata == "KZN"
        )
        assert len(asf_kzn.season_periods) == 2
        assert asf_kzn.season_periods[0].start == date(2026, 1, 1)
        assert asf_kzn.season_periods[0].end == date(2026, 4, 30)
        assert asf_kzn.season_periods[1].start == date(2026, 10, 1)
        assert asf_kzn.season_periods[1].end == date(2026, 10, 25)

    def test_is_active_on_uses_season_periods(
        self, parser: NordwindParser, html: str
    ) -> None:
        routes = parser._extract_routes(html, year=2026)
        kgd_mow = next(
            r
            for r in routes
            if r.origin_iata == "KGD" and r.destination_iata == "MOW"
        )
        # Kaliningrad route is active from 01.01 to 30.11 — so:
        assert kgd_mow.is_active_on(date(2026, 1, 1))
        assert kgd_mow.is_active_on(date(2026, 6, 15))
        assert kgd_mow.is_active_on(date(2026, 11, 30))
        assert not kgd_mow.is_active_on(date(2026, 12, 15))

        asf_kzn = next(
            r
            for r in routes
            if r.origin_iata == "ASF" and r.destination_iata == "KZN"
        )
        assert asf_kzn.is_active_on(date(2026, 3, 1))
        assert asf_kzn.is_active_on(date(2026, 10, 15))
        assert not asf_kzn.is_active_on(date(2026, 7, 1))

    def test_no_transfer_on_any_route(
        self, parser: NordwindParser, html: str
    ) -> None:
        """Nordwind's table does not declare transfers — all routes should be direct."""
        routes = parser._extract_routes(html, year=2026)
        for route in routes:
            assert route.transfer is False
            assert route.transfer_via == []

    def test_all_routes_belong_to_nordwind(
        self, parser: NordwindParser, html: str
    ) -> None:
        routes = parser._extract_routes(html, year=2026)
        for route in routes:
            assert route.airline_id == "nordwind"


class TestErrorHandling:
    def test_raises_on_empty_html(self, parser: NordwindParser) -> None:
        with pytest.raises(ParserError, match=r"0 routes|No <table>"):
            parser._extract_routes("<html><body></body></html>", year=2026)

    def test_raises_on_page_without_tables(self, parser: NordwindParser) -> None:
        with pytest.raises(ParserError, match="No <table>"):
            parser._extract_routes(
                "<html><body><h1>nothing here</h1></body></html>",
                year=2026,
            )

    def test_raises_on_table_with_only_headers(
        self, parser: NordwindParser
    ) -> None:
        html = """
        <html><body>
        <h2>Калининград</h2>
        <table><thead><tr><th>Маршрут</th><th>Период</th><th>Тариф</th></tr></thead>
        <tbody></tbody></table>
        </body></html>
        """
        with pytest.raises(ParserError, match="0 routes"):
            parser._extract_routes(html, year=2026)


class TestSplitRoute:
    def test_bidirectional_arrow(self, parser: NordwindParser) -> None:
        assert parser._split_route("Калининград ↔ Москва") == (
            "Калининград",
            "Москва",
        )

    def test_en_dash(self, parser: NordwindParser) -> None:
        assert parser._split_route("Астрахань – Казань") == (
            "Астрахань",
            "Казань",
        )

    def test_returns_empty_on_no_separator(self, parser: NordwindParser) -> None:
        assert parser._split_route("Без разделителя") == ("", "")


class TestParsePrice:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("3800", 3800),
            ("3 800", 3800),
            ("3 800 ₽", 3800),
            ("13225", 13225),
            ("13 225", 13225),
            ("", None),
            ("нет цены", None),
        ],
    )
    def test_various_inputs(
        self, parser: NordwindParser, text: str, expected: int | None
    ) -> None:
        assert parser._parse_price(text) == expected
