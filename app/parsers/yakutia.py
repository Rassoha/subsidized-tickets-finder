"""Yakutia Airlines parser.

Source: https://www.yakutia.aero/informatsiya/subsidirovannye-perevozki

The page declares two distinct groups of routes:

1. ``Льготные категории граждан`` — subsidized routes for privileged categories
   (youth, seniors, disabled, large families, military cadets). These are
   open to any RF citizen who falls into one of the categories.

2. ``По прописке в ДВФО`` — routes for residents of the Far-Eastern Federal
   District (regardless of age/disability). Different prices for the same routes.

Each group has the same table layout: ``| # | Route | Price |``. We detect the
group by walking backwards from each table to find the nearest heading.

Yakutia's page is the simplest of the three: no season periods, no transfers
in the static declaration (transfer info is encoded as '*' footnote in route
names — we parse this and mark routes as transfer=True when '*' is present).
"""
from __future__ import annotations

import logging

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from app.models.domain import (
    AirlineInfo,
    EligibilityCategory,
    Program,
    SubsidizedRoute,
)
from app.parsers.base import AirlineParser, ParserError, RouteBuilder

logger = logging.getLogger(__name__)

YAKUTIA_SUBSIDIES_URL = "https://www.yakutia.aero/informatsiya/subsidirovannye-perevozki"

# IATA codes for cities served by Yakutia under the subsidy program.
CITY_TO_IATA: dict[str, str] = {
    "Владивосток": "VVO",
    "Екатеринбург": "SVX",
    "Иркутск": "IKT",
    "Краснодар": "KRR",
    "Минеральные Воды": "MRV",
    "Москва": "MOW",
    "Нерюнгри": "NER",
    "Новосибирск": "OVB",
    "Омск": "OMS",
    "Певек": "PWE",
    "Санкт-Петербург": "LED",
    "Сочи": "AER",
    "Якутск": "YKS",
}

# Routes marked with '*' in the source page are transfer flights (with a
# connection of no more than 24 hours, per Yakutia's footnote).
TRANSFER_MARKER = "*"


class YakutiaParser(AirlineParser):
    """Parser for Yakutia Airlines subsidized flights page."""

    airline_id = "yakutia"
    parser_version = "0.2.0"

    def airline_info(self) -> AirlineInfo:
        return AirlineInfo(
            id=self.airline_id,
            name="Якутия",
            iata="R3",
            icao="SYL",
            subsidies_page_url=YAKUTIA_SUBSIDIES_URL,
            booking_url_pattern=(
                "https://www.yakutia.aero/search"
                "?from={origin}&to={destination}&date={date}"
            ),
        )

    async def fetch_routes(self) -> list[SubsidizedRoute]:
        html = await self._http.get_text(YAKUTIA_SUBSIDIES_URL)
        return self._extract_routes(html)

    # ----- Internal parsing logic -----

    def _extract_routes(self, html: str) -> list[SubsidizedRoute]:
        tree = HTMLParser(html)
        tables = tree.css("table")
        if not tables:
            raise ParserError("No <table> elements found on Yakutia page")

        routes: list[SubsidizedRoute] = []
        for table in tables:
            program = self._detect_program(table)
            if program is None:
                continue
            routes.extend(self._parse_table(table, program=program))

        if not routes:
            raise ParserError(
                "Parsed 0 routes from Yakutia page — page structure may have changed"
            )
        logger.info("Yakutia: parsed %d routes", len(routes))
        return routes

    def _detect_program(self, table) -> Program | None:
        """Walk backwards from a table to find a heading that identifies the group."""
        node = table.prev
        while node is not None:
            text = RouteBuilder.clean(node.text()).lower()
            if not text:
                node = node.prev
                continue
            if "прописк" in text and "двфо" in text:
                return Program.FAR_EAST_DFO_RESIDENTS
            if "льготн" in text and "категор" in text:
                return Program.FAR_EAST
            node = node.prev
        return None

    def _parse_table(self, table, *, program: Program) -> list[SubsidizedRoute]:
        routes: list[SubsidizedRoute] = []
        body = table.css_first("tbody") or table
        for row in body.css("tr"):
            cells = [RouteBuilder.clean(c.text()) for c in row.css("td")]
            if len(cells) < 3:
                continue
            # Layout A: | # | Маршрут | Цена | — route text lives in cells[1].
            # Layout B: | Откуда | Куда | Цена | — the first two cells are the
            # city names themselves («Якутск» | «Санкт-Петербург»). The hyphen
            # inside a city name must not be mistaken for a route separator;
            # the transfer marker «*» rides on the city name and is stripped
            # for the lookup.
            route_text, price_text = cells[1], cells[2]
            if (
                not any(sep in route_text for sep in ("–", "—", "↔"))
                and cells[0] in CITY_TO_IATA
                and cells[1].replace(TRANSFER_MARKER, "").strip() in CITY_TO_IATA
            ):
                route_text = f"{cells[0]} – {cells[1]}"
            route = self._build_route(
                route_text=route_text,
                price_text=price_text,
                program=program,
            )
            if route:
                routes.append(route)
        return routes

    def _build_route(
        self,
        *,
        route_text: str,
        price_text: str,
        program: Program,
    ) -> SubsidizedRoute | None:
        is_transfer = TRANSFER_MARKER in route_text
        clean_route = route_text.replace(TRANSFER_MARKER, "").strip()

        origin_name, destination_name = self._split_route(clean_route)
        if not origin_name or not destination_name:
            logger.debug("Skipping unparseable route row: %r", route_text)
            return None

        origin_iata = CITY_TO_IATA.get(origin_name)
        destination_iata = CITY_TO_IATA.get(destination_name)
        if not origin_iata or not destination_iata:
            logger.warning(
                "Yakutia: no IATA code for %s → %s (skipping). Extend CITY_TO_IATA.",
                origin_name,
                destination_name,
            )
            return None

        price = self._parse_price(price_text)
        if price is None:
            return None

        eligibility = (
            [EligibilityCategory.DFO_RESIDENTS, EligibilityCategory.SVO_VETERANS_DFO]
            if program is Program.FAR_EAST_DFO_RESIDENTS
            else [
                EligibilityCategory.YOUTH_UNDER_23,
                EligibilityCategory.FEMALE_55_PLUS,
                EligibilityCategory.MALE_60_PLUS,
                EligibilityCategory.DISABLED_GROUP_1,
                EligibilityCategory.DISABLED_CHILDREN,
                EligibilityCategory.DISABLED_FROM_CHILDHOOD_2_3,
                EligibilityCategory.LARGE_FAMILY,
                EligibilityCategory.MILITARY_CADET,
            ]
        )

        return SubsidizedRoute(
            airline_id=self.airline_id,
            program=program,
            origin_iata=origin_iata,
            origin_name=origin_name,
            destination_iata=destination_iata,
            destination_name=destination_name,
            max_price_rub=price,
            transfer=is_transfer,
            transfer_via=[],
            season_periods=[],  # Yakutia's page does not declare season periods
            eligibility=eligibility,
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
