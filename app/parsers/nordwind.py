"""Nordwind Airlines parser.

Source: https://nordwindairlines.ru/ru/offers/subsidized-flights

The page has two distinct tables:

1. Kaliningrad program (residents / students of Kaliningrad region)
2. Regional program (open to all RF citizens, 305 routes total)

Each row is a route with a season period and a max price. We parse both tables
and tag routes with the appropriate ``Program``.
"""
from __future__ import annotations

import logging
from datetime import date

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from app.core.http import HttpClient
from app.models.domain import (
    AirlineInfo,
    EligibilityCategory,
    Program,
    SeasonPeriod,
    SubsidizedRoute,
)
from app.parsers.base import AirlineParser, ParserError, RouteBuilder

logger = logging.getLogger(__name__)

NORDWIND_SUBSIDIES_URL = "https://nordwindairlines.ru/ru/offers/subsidized-flights"

# Lookup for Russian city names → IATA codes. This is intentionally a small
# static map — Nordwind publishes only ~30 routes, hardcoding is simpler and
# more reliable than calling an external geo service. Extend as new routes
# appear in the parsed table.
CITY_TO_IATA: dict[str, str] = {
    "Астрахань": "ASF",
    "Барнаул": "BAX",
    "Волгоград": "VOG",
    "Иваново": "IWA",
    "Ижевск": "IJK",
    "Иркутск": "IKT",
    "Казань": "KZN",
    "Калининград": "KGD",
    "Кемерово": "KEJ",
    "Киров": "KVX",
    "Краснодар": "KRR",
    "Курган": "KRO",
    "Магнитогорск": "MQF",
    "Махачкала": "MCX",
    "Минеральные Воды": "MRV",
    "Мурманск": "MMK",
    "Москва": "MOW",
    "Нижнекамск": "NBC",
    "Нижний Новгород": "GOJ",
    "Новокузнецк": "NOZ",
    "Новосибирск": "OVB",
    "Омск": "OMS",
    "Орск": "OSW",
    "Пермь": "PEE",
    "Самара": "KUF",
    "Санкт-Петербург": "LED",
    "Саратов": "RTW",
    "Сочи": "AER",
    "Томск": "TOF",
    "Тюмень": "TJM",
    "Уфа": "UFA",
    "Чебоксары": "CSY",
}


class NordwindParser(AirlineParser):
    """Parser for Nordwind Airlines subsidized flights page."""

    airline_id = "nordwind"
    parser_version = "0.2.0"

    def airline_info(self) -> AirlineInfo:
        return AirlineInfo(
            id=self.airline_id,
            name="Nordwind Airlines",
            iata="N4",
            icao="NWS",
            subsidies_page_url=NORDWIND_SUBSIDIES_URL,
            booking_url_pattern=(
                "https://nordwindairlines.ru/ru/booking"
                "?from={origin}&to={destination}&date={date}"
            ),
        )

    async def fetch_routes(self) -> list[SubsidizedRoute]:
        html = await self._http.get_text(NORDWIND_SUBSIDIES_URL)
        return self._extract_routes(html, year=date.today().year)

    # ----- Internal parsing logic, exposed for unit testing -----

    def _extract_routes(self, html: str, *, year: int) -> list[SubsidizedRoute]:
        tree = HTMLParser(html)
        tables = tree.css("table")
        if not tables:
            raise ParserError("No <table> elements found on Nordwind page")

        routes: list[SubsidizedRoute] = []
        # The page contains 2 tables we care about: Kaliningrad and Regional.
        # We detect which is which by looking at the heading that precedes them.
        for table in tables:
            program = self._detect_program(table)
            if program is None:
                continue
            routes.extend(self._parse_table(table, program=program, year=year))

        if not routes:
            raise ParserError(
                "Parsed 0 routes from Nordwind page — page structure may have changed"
            )
        logger.info("Nordwind: parsed %d routes", len(routes))
        return routes

    def _detect_program(self, table) -> Program | None:  # noqa: ANN001
        """Detect which program a <table> belongs to.

        Strategy: inspect the first data row of the table. Kaliningrad-program
        routes always mention "Калининград" as origin or destination. If neither
        endpoint is Kaliningrad, the table is the regional program (open to all
        RF citizens).

        The previous version walked backwards through siblings to find a
        heading, but Nordwind wraps each table in a container ``<div>``, which
        breaks sibling-based detection. Content-based detection is more robust.
        """
        for row in table.css("tr"):
            cells = [RouteBuilder.clean(c.text()) for c in row.css("td")]
            if not cells:
                continue
            # First data row — header rows have <th>, not <td>, so they are
            # skipped automatically.
            route_text = cells[0].lower()
            if not route_text:
                continue
            if "калининград" in route_text:
                return Program.KALININGRAD
            # Any non-Kaliningrad route with a separator → regional program.
            for sep in ("↔", "—", "–", "-"):
                if sep in route_text:
                    return Program.REGIONAL
            # If we get here, the row has no separator → likely a header or
            # malformed row. Keep scanning.
        return None

    def _parse_table(self, table, *, program: Program, year: int) -> list[SubsidizedRoute]:  # noqa: ANN001
        routes: list[SubsidizedRoute] = []
        body = table.css_first("tbody") or table
        for row in body.css("tr"):
            cells = [RouteBuilder.clean(c.text()) for c in row.css("td")]
            if len(cells) < 3:
                continue  # header or empty
            route_text, period_text, price_text = cells[0], cells[1], cells[2]
            route = self._build_route(
                route_text=route_text,
                period_text=period_text,
                price_text=price_text,
                program=program,
                year=year,
            )
            if route:
                routes.append(route)
        return routes

    def _build_route(
        self,
        *,
        route_text: str,
        period_text: str,
        price_text: str,
        program: Program,
        year: int,
    ) -> SubsidizedRoute | None:
        origin_name, destination_name = self._split_route(route_text)
        if not origin_name or not destination_name:
            logger.debug("Skipping unparseable route row: %r", route_text)
            return None

        origin_iata = CITY_TO_IATA.get(origin_name)
        destination_iata = CITY_TO_IATA.get(destination_name)
        if not origin_iata or not destination_iata:
            logger.warning(
                "Nordwind: no IATA code for %s → %s (skipping). "
                "Extend CITY_TO_IATA map.",
                origin_name,
                destination_name,
            )
            return None

        price = self._parse_price(price_text)
        if price is None:
            logger.debug("Skipping row with unparseable price: %r", price_text)
            return None

        periods = [
            SeasonPeriod(start=start, end=end)
            for start, end in RouteBuilder.parse_season_periods(period_text, year)
        ]

        eligibility = (
            [EligibilityCategory.KALININGRAD_RESIDENTS, EligibilityCategory.KALININGRAD_STUDENTS]
            if program is Program.KALININGRAD
            else [EligibilityCategory.ALL_RF_CITIZENS]
        )

        return SubsidizedRoute(
            airline_id=self.airline_id,
            program=program,
            origin_iata=origin_iata,
            origin_name=origin_name,
            destination_iata=destination_iata,
            destination_name=destination_name,
            max_price_rub=price,
            transfer=False,
            transfer_via=[],
            season_periods=periods,
            eligibility=eligibility,
        )

    @staticmethod
    def _split_route(text: str) -> tuple[str, str]:
        """Split 'Калининград ↔ Москва' or 'Калининград - Москва' into two names."""
        for sep in ("↔", "—", "–", "-"):
            if sep in text:
                left, _, right = text.partition(sep)
                return RouteBuilder.clean(left), RouteBuilder.clean(right)
        return "", ""

    @staticmethod
    def _parse_price(text: str) -> int | None:
        """Parse '3 800' or '3 800 ₽' or '13 225' into an int."""
        digits = "".join(ch for ch in text if ch.isdigit())
        return int(digits) if digits else None
