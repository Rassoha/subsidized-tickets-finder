"""Unit tests for the Aeroflot parser against the live-captured fixture.

Fixture: ``aeroflot_subsidies.html`` — captured from the real page
(https://www.aeroflot.ru/ru-ru/products/subsidized/, 2026-11) after the
anti-bot challenge. The route/price data lives in the embedded CMS payload;
see the parser docstring for the extraction strategy.
"""
from __future__ import annotations

import pytest

from app.models.domain import EligibilityCategory, Program
from app.parsers.aeroflot import AeroflotParser
from app.parsers.base import ParserError


@pytest.fixture
def aeroflot_html(load_fixture) -> str:
    return load_fixture("aeroflot_subsidies.html")


@pytest.fixture
def parser() -> AeroflotParser:
    return AeroflotParser(client=None)


class TestAeroflotExtraction:
    def test_extracts_all_routes(
        self, parser: AeroflotParser, aeroflot_html: str
    ) -> None:
        routes = parser._extract_routes(aeroflot_html)
        # Live page (2026-11): 17 DFO routes + 2 Kaliningrad routes.
        assert len(routes) == 19

    def test_prices_taken_from_adult_fare(
        self, parser: AeroflotParser, aeroflot_html: str
    ) -> None:
        """Route rows have two price cells (adult + child); the parser must
        use the FIRST (adult) one as the max tariff."""
        routes = parser._extract_routes(aeroflot_html)
        dyr_mow = [r for r in routes if (r.origin_iata, r.destination_iata) == ("DYR", "MOW")]
        assert dyr_mow and dyr_mow[0].max_price_rub == 10200  # child fare is 6750

        vvo_mow = [r for r in routes if (r.origin_iata, r.destination_iata) == ("VVO", "MOW")]
        assert vvo_mow and vvo_mow[0].max_price_rub == 10200

    def test_narrow_space_and_nbsp_normalized(
        self, parser: AeroflotParser, aeroflot_html: str
    ) -> None:
        """«Санкт‑Петербург» uses U+2011; prices use narrow spaces (U+202F)."""
        routes = parser._extract_routes(aeroflot_html)
        pairs = {(r.origin_iata, r.destination_iata) for r in routes}
        assert ("VVO", "LED") in pairs  # Владивосток — Санкт‑Петербург

    def test_kaliningrad_program_attribution(
        self, parser: AeroflotParser, aeroflot_html: str
    ) -> None:
        routes = parser._extract_routes(aeroflot_html)
        kgd = [r for r in routes if r.program == Program.KALININGRAD]
        assert {(r.origin_iata, r.destination_iata) for r in kgd} == {
            ("KGD", "MOW"),
            ("KGD", "LED"),
        }
        kgd_mow = next(r for r in kgd if r.destination_iata == "MOW")
        assert kgd_mow.max_price_rub == 3800
        elig = set(kgd_mow.eligibility)
        assert EligibilityCategory.KALININGRAD_RESIDENTS in elig
        assert EligibilityCategory.KALININGRAD_STUDENTS in elig

    def test_far_east_program_attribution(
        self, parser: AeroflotParser, aeroflot_html: str
    ) -> None:
        routes = parser._extract_routes(aeroflot_html)
        far_east = [r for r in routes if r.program == Program.FAR_EAST]
        assert len(far_east) == 17
        khv_gdx = [r for r in far_east if (r.origin_iata, r.destination_iata) == ("KHV", "GDX")]
        elig = set(khv_gdx[0].eligibility)
        assert EligibilityCategory.YOUTH_UNDER_23 in elig
        assert EligibilityCategory.DFO_RESIDENTS not in elig  # not on the page

    def test_intra_dfo_route_prices(
        self, parser: AeroflotParser, aeroflot_html: str
    ) -> None:
        """Intra-DVO routes (hub grids) are parsed with their own fares."""
        routes = parser._extract_routes(aeroflot_html)
        vvo_dyr = [r for r in routes if (r.origin_iata, r.destination_iata) == ("VVO", "DYR")]
        assert vvo_dyr and vvo_dyr[0].max_price_rub == 13400
        khv_uus = [r for r in routes if (r.origin_iata, r.destination_iata) == ("KHV", "UUS")]
        assert khv_uus and khv_uus[0].max_price_rub == 6000


class TestAeroflotMalformed:
    def test_empty_payload_raises(self, parser: AeroflotParser) -> None:
        with pytest.raises(ParserError):
            parser._extract_routes("<html><body><p>ошибка загрузки</p></body></html>")

    def test_unmapped_city_is_skipped_not_fatal(self, parser: AeroflotParser) -> None:
        html = r"""
        {"itemType":"HTML","cmsPlugin":"HtmlCmsPlugin","value":"Новыйсити — Москва"},
        {"itemType":"HTML","cmsPlugin":"HtmlCmsPlugin","value":"<strong>10 200 ₽</strong>"},
        {"itemType":"HTML","cmsPlugin":"HtmlCmsPlugin","value":"Хабаровск — Москва"},
        {"itemType":"HTML","cmsPlugin":"HtmlCmsPlugin","value":"<strong>10 200 ₽</strong>"}
        """
        routes = parser._extract_routes(html)
        assert [(r.origin_iata, r.destination_iata) for r in routes] == [("KHV", "MOW")]

    def test_price_only_after_route_is_attached(self, parser: AeroflotParser) -> None:
        html = r"""
        {"itemType":"HTML","cmsPlugin":"HtmlCmsPlugin","value":"<strong>Маршрут</strong>"},
        {"itemType":"HTML","cmsPlugin":"HtmlCmsPlugin","value":"<strong>10 200 ₽</strong>"},
        {"itemType":"HTML","cmsPlugin":"HtmlCmsPlugin","value":"Хабаровск — Москва"},
        {"itemType":"HTML","cmsPlugin":"HtmlCmsPlugin","value":"<strong>10 200 ₽</strong>"}
        """
        routes = parser._extract_routes(html)
        assert len(routes) == 1
        assert routes[0].max_price_rub == 10200
