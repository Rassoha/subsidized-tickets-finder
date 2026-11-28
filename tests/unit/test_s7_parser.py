"""Unit tests for the S7 parser against the captured live page fixture."""
from __future__ import annotations

import pytest

from app.models.domain import EligibilityCategory, Program, SubsidizedRoute
from app.parsers.base import ParserError
from app.parsers.s7 import S7Parser


@pytest.fixture
def s7_html(load_fixture) -> str:
    return load_fixture("s7_subsidies.html")


@pytest.fixture
def parser() -> S7Parser:
    # Transport is not used in these tests — extraction is called directly.
    return S7Parser(client=None)


class TestS7Extraction:
    def test_extracts_many_routes(self, parser: S7Parser, s7_html: str) -> None:
        routes = parser._extract_routes(s7_html)
        # Live page (2026-11): 285 route rows across 9 categories; after
        # merging categories that share the same program → 89 unique routes.
        assert len(routes) > 80

    def test_all_routes_have_no_price(self, parser: S7Parser, s7_html: str) -> None:
        """S7 does not publish prices on the info page — max_price_rub is None."""
        routes = parser._extract_routes(s7_html)
        assert all(r.max_price_rub is None for r in routes)

    def test_unknown_category_blocks_are_skipped(
        self, parser: S7Parser, s7_html: str
    ) -> None:
        routes = parser._extract_routes(s7_html)
        # Every extracted route belongs to a known program.
        known = set(Program)
        assert all(r.program in known for r in routes)

    def test_dfo_residents_program_present(self, parser: S7Parser, s7_html: str) -> None:
        routes = parser._extract_routes(s7_html)
        dfo = [r for r in routes if r.program == Program.FAR_EAST_DFO_RESIDENTS]
        assert dfo, "Жители ДВФО category must map to FAR_EAST_DFO_RESIDENTS"
        vvo_mow = [r for r in dfo if r.origin_iata == "VVO" and r.destination_iata == "MOW"]
        assert vvo_mow, "Владивосток — Москва must be among DFO routes"

    def test_far_east_categories_merge_eligibility(
        self, parser: S7Parser, s7_html: str
    ) -> None:
        """Youth + pensioners + disabled + families + cadets share the same
        DFO routes — one merged route per (origin, destination, program)."""
        routes = parser._extract_routes(s7_html)
        far_east = [r for r in routes if r.program == Program.FAR_EAST]
        keys = [(r.origin_iata, r.destination_iata) for r in far_east]
        assert len(keys) == len(set(keys)), "duplicate FAR_EAST routes after merge"

        vvo_mow = [r for r in far_east if (r.origin_iata, r.destination_iata) == ("VVO", "MOW")]
        assert vvo_mow, "Владивосток — Москва must exist in the FAR_EAST program"
        elig = set(vvo_mow[0].eligibility)
        assert EligibilityCategory.YOUTH_UNDER_23 in elig
        assert EligibilityCategory.LARGE_FAMILY in elig
        assert EligibilityCategory.MILITARY_CADET in elig
        assert EligibilityCategory.DFO_RESIDENTS not in elig  # separate program

    def test_kaliningrad_routes_present(self, parser: S7Parser, s7_html: str) -> None:
        routes = parser._extract_routes(s7_html)
        kgd = [r for r in routes if r.program == Program.KALININGRAD]
        assert kgd
        pairs = {(r.origin_iata, r.destination_iata) for r in kgd}
        assert ("KGD", "MOW") in pairs
        # Residents + students categories collapse into one merged route.
        elig = set(kgd[0].eligibility)
        assert EligibilityCategory.KALININGRAD_RESIDENTS in elig
        assert EligibilityCategory.KALININGRAD_STUDENTS in elig

    def test_ocean_camp_routes_present(self, parser: S7Parser, s7_html: str) -> None:
        routes = parser._extract_routes(s7_html)
        ocean = [r for r in routes if r.program == Program.OCEAN_CAMP]
        assert ocean, "ВДЦ «Океан» category must map to Program.OCEAN_CAMP"
        elig = set(ocean[0].eligibility)
        assert elig == {EligibilityCategory.OCEAN_CAMP_VOUCHER}

    def test_iata_codes_are_valid(self, parser: S7Parser, s7_html: str) -> None:
        routes = parser._extract_routes(s7_html)
        for r in routes:
            assert len(r.origin_iata) == 3
            assert len(r.destination_iata) == 3
            assert r.origin_iata != r.destination_iata

    def test_city_names_normalized(self, parser: S7Parser, s7_html: str) -> None:
        """Hyphenated and multi-word names survive cleaning."""
        routes = parser._extract_routes(s7_html)
        names = {r.origin_name for r in routes} | {r.destination_name for r in routes}
        assert "Петропавловск-Камчатский" in names or "Минеральные Воды" in names


class TestS7Malformed:
    def test_empty_page_raises(self, parser: S7Parser) -> None:
        with pytest.raises(ParserError):
            parser._extract_routes("<html><body></body></html>")

    def test_page_without_route_lists_raises(self, parser: S7Parser) -> None:
        html = """
        <html><body>
          <div class="Collapsible">
            <div id="molodezh-i-pensionery" class="title">
              <div class="title-text">Молодежь и пенсионеры</div>
            </div>
            <div class="Collapsible__contentInner"><p>текст без маршрутов</p></div>
          </div>
        </body></html>
        """
        with pytest.raises(ParserError):
            parser._extract_routes(html)

    def test_unmapped_city_is_skipped_not_fatal(self, parser: S7Parser) -> None:
        html = """
        <html><body>
          <div class="Collapsible">
            <div id="zhiteli-dalnego-vostoka" class="title">
              <div class="title-text">Жители Дальнего Востока</div>
            </div>
            <div class="Collapsible__contentInner">
              <ul>
                <li>Новыйсити — Москва</li>
                <li>Владивосток — Москва</li>
              </ul>
            </div>
          </div>
        </body></html>
        """
        routes = parser._extract_routes(html)
        assert [(r.origin_iata, r.destination_iata) for r in routes] == [("VVO", "MOW")]


class TestRoutePairRegex:
    def test_hyphenated_multiword_city(self) -> None:
        pairs = S7Parser.parse_route_text("Петропавловск-Камчатский — Москва")
        assert pairs == ("Петропавловск-Камчатский", "Москва")

    def test_multiword_city(self) -> None:
        pairs = S7Parser.parse_route_text("Минеральные Воды — Санкт-Петербург")
        assert pairs == ("Минеральные Воды", "Санкт-Петербург")

    def test_non_route_text_rejected(self) -> None:
        assert S7Parser.parse_route_text("что нужно знать о тарифах") is None
