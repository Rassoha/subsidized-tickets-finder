"""Aeroflot parser (source page rendered via headless browser).

Source: https://www.aeroflot.ru/ru-ru/products/subsidized/ — page
«Субсидированные авиабилеты» (verified live, 2026-11).

Site behaviour:

  - The page is an SPA behind an anti-bot JS challenge («Сейчас будет
    выполнена проверка вашего веб-браузера», served as HTTP 503 with an
    *empty* title). ``PlaywrightClient`` waits the challenge out.
  - Some networks receive a hard IP block page («Доступ к сайту временно
    ограничен владельцем веб-ресурса») instead — reported as ``ParserError``
    so live tests can skip instead of fail.
  - The route/price data lives in the page's embedded CMS state
    (a Nuxt-style JSON payload inside ``<script>``), which is present in the
    initial HTML even before hydration. The DOM itself only shows part of
    the content, so extraction reads the payload rather than the DOM.

Payload shape (``itemType`` stream inside the CMS JSON)::

    "value":"Москва"                                   ← hub heading (ignored)
    "value":"<strong>Маршрут</strong>"                 ← table header
    "value":"Анадырь — Москва"                         ← route row
    "value":"<strong>10 200 ₽</strong>"                ← adult max price
    "value":"<strong>6 750 ₽</strong>"                 ← child price (ignored)
    ...

The first price cell after a route row is the adult fare — the maximum
tariff. Prices use narrow spaces (U+202F) and city names use a non-breaking
hyphen (U+2011) — both normalized before matching.

Program attribution:

  - routes involving Калининград (KGD) → ``Program.KALININGRAD`` (the page's
    «Полёты в Калининград» section: residents / students of the region);
  - everything else → ``Program.FAR_EAST`` (the page lists «Жители ДФО»,
    «Молодёжь», «Пенсионеры», «Инвалиды и сопровождающие», «Многодетные
    семьи» as eligible categories).

Fixture: ``tests/fixtures/aeroflot_subsidies.html`` (captured live).
"""
from __future__ import annotations

import logging
import re

from app.models.domain import (
    AirlineInfo,
    EligibilityCategory,
    Program,
    SubsidizedRoute,
)
from app.parsers.base import ParserError
from app.parsers.playwright_base import PlaywrightAirlineParser

logger = logging.getLogger(__name__)

AEROFLOT_SUBSIDIES_URL = "https://www.aeroflot.ru/ru-ru/products/subsidized/"

#: Marker of Aeroflot's IP block page — a distinct, actionable error.
_BLOCK_PAGE_MARKER = "временно ограничен"

#: JSON-string escapes and typographic characters to normalize before matching.
_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")
_CHAR_REPLACEMENTS = {
    "\u00a0": " ",  # no-break space
    "\u202f": " ",  # narrow no-break space (prices)
    "\u2009": " ",  # thin space
    "\u2011": "-",  # non-breaking hyphen («Санкт‑Петербург»)
}


def _unescape_payload(html: str) -> str:
    """Decode the JS string escapes used inside the embedded CMS payload."""
    text = html.replace("\\u003C", "<").replace("\\u003E", ">")
    text = text.replace("\\u002F", "/").replace('\\"', '"')
    text = _ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), text)
    for src, dst in _CHAR_REPLACEMENTS.items():
        text = text.replace(src, dst)
    return text


#: «Город — Город», hyphenated and multi-word city names allowed.
CITY_PATTERN = r"[А-ЯЁ][А-ЯЁа-яё\-]+(?:\s[А-ЯЁа-яё\-]+)*"
_ROUTE_RE = re.compile(
    r"^(" + CITY_PATTERN + r")\s*[—–]\s*(" + CITY_PATTERN + r")$"
)
_PRICE_RE = re.compile(r"^([0-9][0-9 ]*[0-9])\s*(?:₽|руб)")

#: ``itemType`` values that carry user-visible text in the CMS stream.
_VALUE_RE = re.compile(
    r'"itemType":"(?:HTML|TYPOGRAPHY)",[^{}]*?"value":"([^"]{2,200})"'
)

CITY_TO_IATA: dict[str, str] = {
    "Анадырь": "DYR",
    "Благовещенск": "BQS",
    "Владивосток": "VVO",
    "Горно-Алтайск": "RGK",
    "Иркутск": "IKT",
    "Калининград": "KGD",
    "Красноярск": "KJA",
    "Магадан": "GDX",
    "Москва": "MOW",
    "Мурманск": "MMK",
    "Норильск": "NSK",
    "Новосибирск": "OVB",
    "Петропавловск-Камчатский": "PKC",
    "Салехард": "SLY",
    "Санкт-Петербург": "LED",
    "Симферополь": "SIP",
    "Сочи": "AER",
    "Улан-Удэ": "UUD",
    "Хабаровск": "KHV",
    "Южно-Сахалинск": "UUS",
    "Якутск": "YKS",
}

#: Eligible categories declared by the page's program sections.
_FAR_EAST_ELIGIBILITY = [
    EligibilityCategory.YOUTH_UNDER_23,
    EligibilityCategory.FEMALE_55_PLUS,
    EligibilityCategory.MALE_60_PLUS,
    EligibilityCategory.DISABLED_GROUP_1,
    EligibilityCategory.DISABLED_FROM_CHILDHOOD_2_3,
    EligibilityCategory.LARGE_FAMILY,
]
_KALININGRAD_ELIGIBILITY = [
    EligibilityCategory.KALININGRAD_RESIDENTS,
    EligibilityCategory.KALININGRAD_STUDENTS,
]


class AeroflotParser(PlaywrightAirlineParser):
    """Parser for the Aeroflot subsidized tickets page."""

    airline_id = "aeroflot"
    parser_version = "0.2.0"

    def airline_info(self) -> AirlineInfo:
        return AirlineInfo(
            id=self.airline_id,
            name="Аэрофлот",
            iata="SU",
            icao="AFL",
            subsidies_page_url=AEROFLOT_SUBSIDIES_URL,
            booking_url_pattern=(
                "https://www.aeroflot.ru/ru-ru/booking"
                "?origin={origin}&destination={destination}&departureDate={date}"
            ),
        )

    async def fetch_routes(self) -> list[SubsidizedRoute]:
        html = await self.client().get_html(AEROFLOT_SUBSIDIES_URL, settle_sec=2.0)
        if _BLOCK_PAGE_MARKER in html:
            raise ParserError(
                "aeroflot.ru returned its IP block page («Доступ к сайту "
                "временно ограничен»). The site is unreachable from this "
                "network — try from another network or via VPN."
            )
        return self._extract_routes(html)

    # ----- Internal parsing logic, exposed for unit testing -----

    def _extract_routes(self, html: str) -> list[SubsidizedRoute]:
        text = _unescape_payload(html)
        values = [
            v.replace("<strong>", "").replace("</strong>", "").strip()
            for v in _VALUE_RE.findall(text)
        ]
        if not values:
            raise ParserError(
                "No CMS content found on Aeroflot page — structure may have changed"
            )

        routes: list[SubsidizedRoute] = []
        seen: set[tuple[str, str]] = set()

        for value in values:
            route_match = _ROUTE_RE.match(value)
            if route_match:
                origin_name, destination_name = route_match.groups()
                origin_iata = CITY_TO_IATA.get(origin_name)
                destination_iata = CITY_TO_IATA.get(destination_name)
                if not origin_iata or not destination_iata:
                    logger.warning(
                        "Aeroflot: no IATA code for %s → %s (skipping). "
                        "Extend CITY_TO_IATA.",
                        origin_name,
                        destination_name,
                    )
                    continue
                key = (origin_iata, destination_iata)
                if key in seen:
                    continue
                seen.add(key)
                routes.append(
                    self._build_route(
                        origin_iata=origin_iata,
                        origin_name=origin_name,
                        destination_iata=destination_iata,
                        destination_name=destination_name,
                    )
                )
                continue

            price_match = _PRICE_RE.match(value)
            if price_match and routes and routes[-1].max_price_rub is None:
                digits = re.sub(r"[^0-9]", "", price_match.group(1))
                routes[-1].max_price_rub = int(digits)

        routes = [r for r in routes if r is not None]
        if not routes:
            raise ParserError(
                "Parsed 0 routes from Aeroflot page — page structure may have changed"
            )
        logger.info("Aeroflot: parsed %d routes", len(routes))
        return routes

    @staticmethod
    def _build_route(
        *,
        origin_iata: str,
        origin_name: str,
        destination_iata: str,
        destination_name: str,
    ) -> SubsidizedRoute:
        is_kaliningrad = "KGD" in (origin_iata, destination_iata)
        return SubsidizedRoute(
            airline_id="aeroflot",
            program=Program.KALININGRAD if is_kaliningrad else Program.FAR_EAST,
            origin_iata=origin_iata,
            origin_name=origin_name,
            destination_iata=destination_iata,
            destination_name=destination_name,
            max_price_rub=None,  # filled from the following price cell
            season_periods=[],
            eligibility=(
                list(_KALININGRAD_ELIGIBILITY)
                if is_kaliningrad
                else list(_FAR_EAST_ELIGIBILITY)
            ),
        )
