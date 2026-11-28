"""Unit tests for UralAirlinesParser."""
from __future__ import annotations

import pytest

from app.models.domain import EligibilityCategory, Program
from app.parsers import UralAirlinesParser
from app.parsers.base import ParserError


@pytest.fixture
def parser() -> UralAirlinesParser:
    return UralAirlinesParser()


@pytest.fixture
def html(load_fixture) -> str:
    return load_fixture("uralairlines_subsidies.html")


class TestAirlineInfo:
    def test_basic_metadata(self, parser: UralAirlinesParser) -> None:
        info = parser.airline_info()
        assert info.id == "ural_airlines"
        assert info.name == "Уральские авиалинии"
        assert info.iata == "U6"
        assert info.icao == "SVR"
        assert "uralairlines.ru" in str(info.subsidies_page_url)


class TestExtractRoutes:
    def test_returns_non_empty_list(self, parser: UralAirlinesParser, html: str) -> None:
        routes = parser._extract_routes(html)
        assert len(routes) > 0

    def test_total_unique_route_count(
        self, parser: UralAirlinesParser, html: str
    ) -> None:
        """Fixture has:

        Far East (3 unique, 5 rows):
          - Благовещенск – Москва (also appears in Многодетные)
          - Благовещенск – Сочи трансфер
          - Екатеринбург – Владивосток (also appears in Многодетные)
          - Иркутск – Санкт-Петербург
          - Чита – Москва (also appears in Инвалиды)
        Kaliningrad: 2 unique
        DFO residents: 3 unique

        Total unique: 5 + 2 + 3 = 10
        """
        routes = parser._extract_routes(html)
        assert len(routes) == 10

    def test_far_east_routes_count(self, parser: UralAirlinesParser, html: str) -> None:
        routes = parser._extract_routes(html)
        far_east = [r for r in routes if r.program is Program.FAR_EAST]
        assert len(far_east) == 5

    def test_kaliningrad_routes_count(
        self, parser: UralAirlinesParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        kaliningrad = [r for r in routes if r.program is Program.KALININGRAD]
        assert len(kaliningrad) == 2

    def test_dfo_residents_routes_count(
        self, parser: UralAirlinesParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        dfo = [r for r in routes if r.program is Program.FAR_EAST_DFO_RESIDENTS]
        assert len(dfo) == 3

    def test_eligibility_merged_across_sections(
        self, parser: UralAirlinesParser, html: str
    ) -> None:
        """Благовещенск – Москва appears in 3 sections (Молодёжь, Многодетные, ДФО residents).

        The Far-East program route should accumulate eligibility from the first
        two sections (Молодёжь + Многодетные). The DFO residents version is a
        separate route (different program, different price).
        """
        routes = parser._extract_routes(html)
        bqs_mow_far_east = next(
            r
            for r in routes
            if r.origin_iata == "BQS"
            and r.destination_iata == "MOW"
            and r.program is Program.FAR_EAST
        )
        # Should include categories from both Молодёжь and Многодетные sections.
        assert EligibilityCategory.YOUTH_UNDER_23 in bqs_mow_far_east.eligibility
        assert EligibilityCategory.LARGE_FAMILY in bqs_mow_far_east.eligibility
        # Should NOT include DFO residents (that's a different route with
        # different price and program).
        assert EligibilityCategory.DFO_RESIDENTS not in bqs_mow_far_east.eligibility

    def test_transfer_route_parsed_correctly(
        self, parser: UralAirlinesParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        bqs_aer = next(
            r
            for r in routes
            if r.origin_iata == "BQS" and r.destination_iata == "AER"
        )
        assert bqs_aer.transfer is True
        # The source page uses accusative case ("через Москву"), which we
        # preserve as-is — normalization to nominative is out of scope.
        assert "Москву" in bqs_aer.transfer_via
        assert "Екатеринбург" in bqs_aer.transfer_via

    def test_direct_route_has_no_transfer(
        self, parser: UralAirlinesParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        bqs_mow = next(
            r
            for r in routes
            if r.origin_iata == "BQS"
            and r.destination_iata == "MOW"
            and r.program is Program.FAR_EAST
        )
        assert bqs_mow.transfer is False
        assert bqs_mow.transfer_via == []

    def test_specific_route_prices(self, parser: UralAirlinesParser, html: str) -> None:
        routes = parser._extract_routes(html)
        by_key = {
            (r.origin_iata, r.destination_iata, r.program): r for r in routes
        }
        assert by_key[("BQS", "MOW", Program.FAR_EAST)].max_price_rub == 6400
        assert by_key[("BQS", "AER", Program.FAR_EAST)].max_price_rub == 9500
        assert by_key[("SVX", "VVO", Program.FAR_EAST)].max_price_rub == 6400
        assert by_key[("IKT", "LED", Program.FAR_EAST)].max_price_rub == 6300
        assert by_key[("HTA", "MOW", Program.FAR_EAST)].max_price_rub == 6200
        assert by_key[("ZIA", "KGD", Program.KALININGRAD)].max_price_rub == 3800
        assert by_key[("LED", "KGD", Program.KALININGRAD)].max_price_rub == 3500
        assert by_key[
            ("BQS", "MOW", Program.FAR_EAST_DFO_RESIDENTS)
        ].max_price_rub == 9700
        assert by_key[
            ("VVO", "LED", Program.FAR_EAST_DFO_RESIDENTS)
        ].max_price_rub == 10200

    def test_moscow_airport_codes_distinct(
        self, parser: UralAirlinesParser, html: str
    ) -> None:
        """Жуковский and Домодедово are distinct IATA codes — make sure both map."""
        routes = parser._extract_routes(html)
        kaliningrad_routes = [
            r for r in routes if r.program is Program.KALININGRAD
        ]
        iata_codes = {(r.origin_iata, r.destination_iata) for r in kaliningrad_routes}
        assert ("ZIA", "KGD") in iata_codes
        assert ("LED", "KGD") in iata_codes

    def test_all_routes_belong_to_ural_airlines(
        self, parser: UralAirlinesParser, html: str
    ) -> None:
        routes = parser._extract_routes(html)
        for route in routes:
            assert route.airline_id == "ural_airlines"


class TestErrorHandling:
    def test_raises_on_empty_html(self, parser: UralAirlinesParser) -> None:
        with pytest.raises(ParserError):
            parser._extract_routes("<html><body></body></html>")

    def test_raises_on_page_without_tables(self, parser: UralAirlinesParser) -> None:
        with pytest.raises(ParserError, match="No <table>"):
            parser._extract_routes(
                "<html><body><h1>nothing here</h1></body></html>"
            )


class TestSplitRoute:
    def test_en_dash(self, parser: UralAirlinesParser) -> None:
        assert parser._split_route("Благовещенск – Москва") == (
            "Благовещенск",
            "Москва",
        )

    def test_returns_empty_on_no_separator(self, parser: UralAirlinesParser) -> None:
        assert parser._split_route("Без разделителя") == ("", "")
