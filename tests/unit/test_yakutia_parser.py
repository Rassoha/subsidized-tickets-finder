"""Unit tests for YakutiaParser."""
from __future__ import annotations

import pytest

from app.models.domain import EligibilityCategory, Program
from app.parsers import YakutiaParser
from app.parsers.base import ParserError


@pytest.fixture
def parser() -> YakutiaParser:
    return YakutiaParser()


@pytest.fixture
def html(load_fixture) -> str:
    return load_fixture("yakutia_subsidies.html")


class TestAirlineInfo:
    def test_basic_metadata(self, parser: YakutiaParser) -> None:
        info = parser.airline_info()
        assert info.id == "yakutia"
        assert info.name == "Якутия"
        assert info.iata == "R3"
        assert info.icao == "SYL"
        assert "yakutia.aero" in str(info.subsidies_page_url)


class TestExtractRoutes:
    def test_returns_non_empty_list(self, parser: YakutiaParser, html: str) -> None:
        routes = parser._extract_routes(html)
        assert len(routes) > 0

    def test_total_route_count(self, parser: YakutiaParser, html: str) -> None:
        """Fixture has 10 льготные + 5 ДФО = 15 routes."""
        routes = parser._extract_routes(html)
        assert len(routes) == 15

    def test_far_east_program_count(self, parser: YakutiaParser, html: str) -> None:
        routes = parser._extract_routes(html)
        far_east = [r for r in routes if r.program is Program.FAR_EAST]
        assert len(far_east) == 10

    def test_dfo_residents_program_count(
        self, parser: YakutiaParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        dfo = [r for r in routes if r.program is Program.FAR_EAST_DFO_RESIDENTS]
        assert len(dfo) == 5

    def test_far_east_eligibility_categories(
        self, parser: YakutiaParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        far_east = [r for r in routes if r.program is Program.FAR_EAST]
        for route in far_east:
            assert EligibilityCategory.YOUTH_UNDER_23 in route.eligibility
            assert EligibilityCategory.FEMALE_55_PLUS in route.eligibility
            assert EligibilityCategory.LARGE_FAMILY in route.eligibility
            assert EligibilityCategory.MILITARY_CADET in route.eligibility

    def test_dfo_residents_eligibility_categories(
        self, parser: YakutiaParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        dfo = [r for r in routes if r.program is Program.FAR_EAST_DFO_RESIDENTS]
        for route in dfo:
            assert EligibilityCategory.DFO_RESIDENTS in route.eligibility
            assert EligibilityCategory.SVO_VETERANS_DFO in route.eligibility

    def test_specific_route_prices(self, parser: YakutiaParser, html: str) -> None:
        routes = parser._extract_routes(html)
        by_pair_program = {
            (r.origin_iata, r.destination_iata, r.program): r for r in routes
        }
        # Far East program
        assert by_pair_program[
            ("NER", "MOW", Program.FAR_EAST)
        ].max_price_rub == 7100
        assert by_pair_program[
            ("YKS", "IKT", Program.FAR_EAST)
        ].max_price_rub == 2500
        assert by_pair_program[
            ("YKS", "MOW", Program.FAR_EAST)
        ].max_price_rub == 7000
        # DFO residents program
        assert by_pair_program[
            ("NER", "MOW", Program.FAR_EAST_DFO_RESIDENTS)
        ].max_price_rub == 9700
        assert by_pair_program[
            ("YKS", "MOW", Program.FAR_EAST_DFO_RESIDENTS)
        ].max_price_rub == 9200

    def test_transfer_marker_detected(self, parser: YakutiaParser, html: str) -> None:
        routes = parser._extract_routes(html)
        # Певек – Москва* and Якутск – Сочи* should be marked as transfer.
        pevek_mow = next(
            r
            for r in routes
            if r.origin_iata == "PWE" and r.destination_iata == "MOW"
        )
        yakutsk_sochi = next(
            r
            for r in routes
            if r.origin_iata == "YKS" and r.destination_iata == "AER"
        )
        assert pevek_mow.transfer is True
        assert yakutsk_sochi.transfer is True

        # Direct routes should not be marked as transfer.
        ner_mow = next(
            r
            for r in routes
            if r.origin_iata == "NER" and r.destination_iata == "MOW"
        )
        assert ner_mow.transfer is False

    def test_no_season_periods(self, parser: YakutiaParser, html: str) -> None:
        """Yakutia's page does not declare season periods."""
        routes = parser._extract_routes(html)
        for route in routes:
            assert route.season_periods == []

    def test_all_routes_belong_to_yakutia(
        self, parser: YakutiaParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        for route in routes:
            assert route.airline_id == "yakutia"


class TestErrorHandling:
    def test_raises_on_empty_html(self, parser: YakutiaParser) -> None:
        with pytest.raises(ParserError):
            parser._extract_routes("<html><body></body></html>")

    def test_raises_on_page_without_tables(self, parser: YakutiaParser) -> None:
        with pytest.raises(ParserError, match="No <table>"):
            parser._extract_routes(
                "<html><body><h1>nothing here</h1></body></html>"
            )


class TestSplitRoute:
    def test_en_dash(self, parser: YakutiaParser) -> None:
        assert parser._split_route("Нерюнгри – Москва") == (
            "Нерюнгри",
            "Москва",
        )

    def test_returns_empty_on_no_separator(self, parser: YakutiaParser) -> None:
        assert parser._split_route("Без разделителя") == ("", "")


class TestTwoCellLayout:
    def test_origin_and_destination_in_separate_cells(
        self, parser: YakutiaParser, load_fixture
    ) -> None:
        """Some tables list cities in two cells («Якутск» | «Санкт-Петербург»);
        the hyphen inside a city name must not split the route."""
        routes = parser._extract_routes(load_fixture("yakutia_subsidies.html"))
        yks_svx = [
            r
            for r in routes
            if r.origin_iata == "YKS" and r.destination_iata == "SVX"
        ]
        assert len(yks_svx) == 1
        assert yks_svx[0].origin_name == "Якутск"
        assert yks_svx[0].destination_name == "Екатеринбург"
        assert yks_svx[0].max_price_rub == 6900

    def test_transfer_marker_in_two_cell_row(self, parser: YakutiaParser, load_fixture) -> None:
        routes = parser._extract_routes(load_fixture("yakutia_subsidies.html"))
        pwe_krr = [
            r
            for r in routes
            if r.origin_iata == "PWE" and r.destination_iata == "KRR"
        ]
        assert pwe_krr and pwe_krr[0].transfer is True
        assert pwe_krr[0].destination_name == "Краснодар"
