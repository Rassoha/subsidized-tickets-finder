"""Ural Airlines parser.

Source: https://www.uralairlines.ru/subsidized-transportation

The page contains several sections, each with its own table of routes:

  - «Молодежь, пенсионеры, дети, курсанты» → Program.FAR_EAST
  - «Многодетные семьи»                      → Program.FAR_EAST
  - «Пассажиры с инвалидностью»              → Program.FAR_EAST
  - «Жители и учащиеся ВУЗов Калининграда»    → Program.KALININGRAD
  - «Жители ДВФО»                            → Program.FAR_EAST_DFO_RESIDENTS

The three Far-East sub-tables share the same set of routes and prices — they
differ only in eligibility category. We deduplicate by route+price and merge
the eligibility lists.

Each table row has the layout:

    | Маршрут | (обратный маршрут) | Цена |

Some routes include a transfer note like «трансфер через Екатеринбург», which
we capture as ``transfer=True`` + ``transfer_via=[...]``.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from app.core.http import HttpClient
from app.models.domain import (
    AirlineInfo,
    EligibilityCategory,
    Program,
    SubsidizedRoute,
)
from app.parsers.base import AirlineParser, ParserError, RouteBuilder

logger = logging.getLogger(__name__)

URAL_AIRLINES_SUBSIDIES_URL = "https://www.uralairlines.ru/subsidized-transportation"

CITY_TO_IATA: dict[str, str] = {
    "Благовещенск": "BQS",
    "Владивосток": "VVO",
    "Геленджик": "GDZ",
    "Екатеринбург": "SVX",
    "Иркутск": "IKT",
    "Калининград": "KGD",
    "Краснодар": "KRR",
    "Москва": "MOW",
    "Москва (Домодедово)": "DME",
    "Москва (Жуковский)": "ZIA",
    "Минеральные Воды": "MRV",
    "Санкт-Петербург": "LED",
    "Сочи": "AER",
    "Хабаровск": "KHV",
    "Чита": "HTA",
}

# Eligibility categories associated with each section heading on the page.
SECTION_ELIGIBILITY: dict[str, list[EligibilityCategory]] = {
    "молодеж": [
        EligibilityCategory.YOUTH_UNDER_23,
        EligibilityCategory.FEMALE_55_PLUS,
        EligibilityCategory.MALE_60_PLUS,
        EligibilityCategory.MILITARY_CADET,
    ],
    "многодетн": [EligibilityCategory.LARGE_FAMILY],
    "инвалидн": [
        EligibilityCategory.DISABLED_GROUP_1,
        EligibilityCategory.DISABLED_CHILDREN,
        EligibilityCategory.DISABLED_FROM_CHILDHOOD_2_3,
    ],
    "калининград": [
        EligibilityCategory.KALININGRAD_RESIDENTS,
        EligibilityCategory.KALININGRAD_STUDENTS,
    ],
    "дальневосточн": [
        EligibilityCategory.DFO_RESIDENTS,
        EligibilityCategory.SVO_VETERANS_DFO,
    ],
}

# Section heading → Program.
SECTION_PROGRAM: dict[str, Program] = {
    "молодеж": Program.FAR_EAST,
    "многодетн": Program.FAR_EAST,
    "инвалидн": Program.FAR_EAST,
    "калининград": Program.KALININGRAD,
    "дальневосточн": Program.FAR_EAST_DFO_RESIDENTS,
}


class UralAirlinesParser(AirlineParser):
    """Parser for Ural Airlines subsidized flights page."""

    airline_id = "ural_airlines"
    parser_version = "0.2.0"

    def airline_info(self) -> AirlineInfo:
        return AirlineInfo(
            id=self.airline_id,
            name="Уральские авиалинии",
            iata="U6",
            icao="SVR",
            subsidies_page_url=URAL_AIRLINES_SUBSIDIES_URL,
            booking_url_pattern=(
                "https://www.uralairlines.ru/search"
                "?from={origin}&to={destination}&date={date}"
            ),
        )

    async def fetch_routes(self) -> list[SubsidizedRoute]:
        html = await self._http.get_text(URAL_AIRLINES_SUBSIDIES_URL)
        return self._extract_routes(html)

    # ----- Internal parsing logic -----

    def _extract_routes(self, html: str) -> list[SubsidizedRoute]:
        tree = HTMLParser(html)
        tables = tree.css("table")
        if not tables:
            raise ParserError("No <table> elements found on Ural Airlines page")

        # Collect (route_key, route, eligibility) tuples from all tables, then
        # merge rows that refer to the same route across multiple eligibility
        # sections (e.g. "Молодёжь" + "Многодетные" + "Инвалиды" — same routes).
        seen: dict[tuple[str, str, str, int], SubsidizedRoute] = defaultdict(
            lambda: SubsidizedRoute(  # placeholder, overwritten below
                airline_id=self.airline_id,
                program=Program.FAR_EAST,
                origin_iata="",
                origin_name="",
                destination_iata="",
                destination_name="",
                max_price_rub=0,
            )
        )

        for table in tables:
            section_key, program, eligibility = self._detect_section(table)
            if section_key is None:
                continue
            for row in self._parse_table(table):
                # Override the placeholder program set in _build_route with the
                # program detected from the section heading. Two different
                # sections may declare the same route (same origin/destination,
                # same price) under different programs — we keep them as
                # separate SubsidizedRoute entries.
                row = row.model_copy(update={"program": program})
                key = (row.origin_iata, row.destination_iata, row.program.value, row.max_price_rub)
                existing = seen.get(key)
                if existing is None:
                    seen[key] = row.model_copy(update={"eligibility": list(eligibility)})
                else:
                    # Same route appears in two sections of the same program
                    # (e.g. "Молодёжь" + "Многодетные" — both FAR_EAST) →
                    # merge eligibility into a single route.
                    merged = list(set(existing.eligibility) | set(eligibility))
                    existing.eligibility = merged

        routes = list(seen.values())
        if not routes:
            raise ParserError(
                "Parsed 0 routes from Ural Airlines page — page structure may have changed"
            )
        logger.info("Ural Airlines: parsed %d unique routes", len(routes))
        return routes

    def _detect_section(
        self, table  # noqa: ANN001
    ) -> tuple[str | None, Program, list[EligibilityCategory]]:
        """Find the nearest preceding heading and map it to (section_key, program, eligibility)."""
        node = table.prev
        while node is not None:
            text = RouteBuilder.clean(node.text()).lower()
            if not text:
                node = node.prev
                continue
            for key, program in SECTION_PROGRAM.items():
                if key in text:
                    return key, program, SECTION_ELIGIBILITY.get(key, [])
            node = node.prev
        return None, Program.FAR_EAST, []

    def _parse_table(self, table) -> list[SubsidizedRoute]:  # noqa: ANN001
        routes: list[SubsidizedRoute] = []
        body = table.css_first("tbody") or table
        for row in body.css("tr"):
            cells = [RouteBuilder.clean(c.text()) for c in row.css("td")]
            if len(cells) < 3:
                continue
            # Layout: | Маршрут | Обратный маршрут | Цена |
            route_text, _, price_text = cells[0], cells[1], cells[2]
            route = self._build_route(route_text=route_text, price_text=price_text)
            if route:
                routes.append(route)
        return routes

    def _build_route(self, *, route_text: str, price_text: str) -> SubsidizedRoute | None:
        # Routes look like:
        #   "Благовещенск – Москва"
        #   "Благовещенск – Сочи  трансфер через Москву, Екатеринбург"
        transfer_via: list[str] = []
        if "трансфер" in route_text.lower():
            # Split on "трансфер" — left part is the route, right part lists cities.
            head, _, tail = route_text.lower().partition("трансфер")
            route_part = route_text[: len(head)]
            transfer_cities = route_text[len(head) + len("трансфер"):]
            transfer_via = [
                RouteBuilder.clean(c)
                for c in transfer_cities.replace("через", "").split(",")
                if RouteBuilder.clean(c)
            ]
        else:
            route_part = route_text

        origin_name, destination_name = self._split_route(route_part)
        if not origin_name or not destination_name:
            logger.debug("Skipping unparseable route row: %r", route_text)
            return None

        origin_iata = CITY_TO_IATA.get(origin_name)
        destination_iata = CITY_TO_IATA.get(destination_name)
        if not origin_iata or not destination_iata:
            logger.warning(
                "Ural Airlines: no IATA code for %s → %s (skipping). Extend CITY_TO_IATA.",
                origin_name,
                destination_name,
            )
            return None

        price = self._parse_price(price_text)
        if price is None:
            return None

        return SubsidizedRoute(
            airline_id=self.airline_id,
            program=Program.FAR_EAST,  # overridden by the dispatcher in _extract_routes
            origin_iata=origin_iata,
            origin_name=origin_name,
            destination_iata=destination_iata,
            destination_name=destination_name,
            max_price_rub=price,
            transfer=bool(transfer_via),
            transfer_via=transfer_via,
            season_periods=[],
            eligibility=[],  # filled in by the dispatcher
        )

    @staticmethod
    def _split_route(text: str) -> tuple[str, str]:
        for sep in ("–", "—", "-"):
            if sep in text:
                left, _, right = text.partition(sep)
                return RouteBuilder.clean(left), RouteBuilder.clean(right)
        return "", ""

    @staticmethod
    def _parse_price(text: str) -> int | None:
        digits = "".join(ch for ch in text if ch.isdigit())
        return int(digits) if digits else None
