"""S7 Airlines parser (source page rendered via headless browser).

Source: https://www.s7.ru/ru/info/subsidirovannye-tarify — page «Льготные
тарифы». s7.ru is a client-side SPA: the raw HTML contains only the shell,
so the page must be rendered by Chromium (Playwright) and the extraction
runs on the DOM *after* the content XHR resolves — hence
``wait_for_text`` in ``fetch_routes``.

Page structure (verified live, 2026-11):

    <div class="pages-accordion">
      <div class="Collapsible">                       ← one per category
        <span class="Collapsible__trigger">
          <div id="zhiteli-dalnego-vostoka" class="title">
            <div class="title-text">Жители Дальнего Востока</div>
          </div>
        </span>
        <div class="Collapsible__contentInner">
          ...
          <strong>Направления, субсидируемые государством туда и обратно:</strong>
          <ul>
            <li>Благовещенск — Москва</li>
            <li>Владивосток — Минеральные Воды</li>
            ...
          </ul>
        </div>
      </div>
      ...9 collapsible blocks total...
    </div>

S7 does **not** publish prices on this page (they appear only in the booking
flow), so every route is stored with ``max_price_rub=None``. Several
categories (youth / pensioners / disabled / large families / cadets) list
the *same* DFO routes — those are merged into one route per program with
the eligibility list unioned, mirroring the Ural Airlines approach.

Fixture: ``tests/fixtures/s7_subsidies.html`` (captured from the live page).
"""
from __future__ import annotations

import logging
import re
from collections import defaultdict

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from app.core.playwright_client import PlaywrightClient
from app.models.domain import (
    AirlineInfo,
    EligibilityCategory,
    Program,
    SubsidizedRoute,
)
from app.parsers.base import ParserError, RouteBuilder
from app.parsers.playwright_base import PlaywrightAirlineParser

logger = logging.getLogger(__name__)

S7_SUBSIDIES_URL = "https://www.s7.ru/ru/info/subsidirovannye-tarify"

#: Text that must appear in the rendered body before we read the DOM.
_S7_CONTENT_MARKER = "льготные тарифы"

CITY_TO_IATA: dict[str, str] = {
    "Анадырь": "DYR",
    "Благовещенск": "BQS",
    "Владивосток": "VVO",
    "Горно-Алтайск": "RGK",
    "Екатеринбург": "SVX",
    "Иркутск": "IKT",
    "Калининград": "KGD",
    "Красноярск": "KJA",
    "Кызыл": "KYZ",
    "Магадан": "GDX",
    "Минеральные Воды": "MRV",
    "Мирный": "MJZ",
    "Москва": "MOW",
    "Нерюнгри": "NER",
    "Нижневартовск": "NJC",
    "Новосибирск": "OVB",
    "Норильск": "NSK",
    "Петропавловск-Камчатский": "PKC",
    "Санкт-Петербург": "LED",
    "Сочи": "AER",
    "Улан-Удэ": "UUD",
    "Уфа": "UFA",
    "Хабаровск": "KHV",
    "Челябинск": "CEK",
    "Чита": "HTA",
    "Южно-Сахалинск": "UUS",
    "Якутск": "YKS",
}

#: Accordion ``div.title`` id → (program, eligibility categories).
#: Ids are stable anchors used by the page's own table of contents.
_CATEGORY_MAP: dict[str, tuple[Program, list[EligibilityCategory]]] = {
    "semi-s-detmi-do-18-let": (
        Program.REGIONAL,
        [EligibilityCategory.ALL_RF_CITIZENS],
    ),
    "molodezh-i-pensionery": (
        Program.FAR_EAST,
        [
            EligibilityCategory.YOUTH_UNDER_23,
            EligibilityCategory.FEMALE_55_PLUS,
            EligibilityCategory.MALE_60_PLUS,
        ],
    ),
    "passazhiry-s-ogranichennymi-vozmozhnostyami": (
        Program.FAR_EAST,
        [
            EligibilityCategory.DISABLED_GROUP_1,
            EligibilityCategory.DISABLED_FROM_CHILDHOOD_2_3,
        ],
    ),
    "mnogodetnye-semi": (
        Program.FAR_EAST,
        [EligibilityCategory.LARGE_FAMILY],
    ),
    "zhiteli-dalnego-vostoka": (
        Program.FAR_EAST_DFO_RESIDENTS,
        [EligibilityCategory.DFO_RESIDENTS],
    ),
    "deti-do-17-let-otpravlyayuschiesya-vo-vserossiyskiy-detskiy-tsentr-okean": (
        Program.OCEAN_CAMP,
        [EligibilityCategory.OCEAN_CAMP_VOUCHER],
    ),
    "zhiteli-kaliningradskoy-oblasti": (
        Program.KALININGRAD,
        [EligibilityCategory.KALININGRAD_RESIDENTS],
    ),
    "studenty-vysshikh-uchebnykh-zavedeniy-raspolozhennykh-na-territorii-kaliningradskoy-oblasti": (
        Program.KALININGRAD,
        [EligibilityCategory.KALININGRAD_STUDENTS],
    ),
    "kursanty-voennykh-obrazovatelnykh-organizatsiy-starshe-23-let": (
        Program.FAR_EAST,
        [EligibilityCategory.MILITARY_CADET],
    ),
}

#: «Город — Город», allowing hyphenated and multi-word city names.
_ROUTE_RE = re.compile(
    r"^([А-ЯЁ][А-ЯЁа-яё\-]+(?:\s[А-ЯЁа-яё\-]+)*)\s*[—–-]\s*"
    r"([А-ЯЁ][А-ЯЁа-яё\-]+(?:\s[А-ЯЁа-яё\-]+)*)\s*$"
)


class S7Parser(PlaywrightAirlineParser):
    """Parser for the S7 Airlines «Льготные тарифы» page."""

    airline_id = "s7"
    parser_version = "0.1.0"

    def airline_info(self) -> AirlineInfo:
        return AirlineInfo(
            id=self.airline_id,
            name="S7 Airlines",
            iata="S7",
            icao="SBI",
            subsidies_page_url=S7_SUBSIDIES_URL,
            booking_url_pattern=(
                "https://www.s7.ru/ru/booking/?origin={origin}&destination={destination}"
                "&departureDate={date}"
            ),
        )

    async def fetch_routes(self) -> list[SubsidizedRoute]:
        html = await self.client().get_html(
            S7_SUBSIDIES_URL, wait_for_text=_S7_CONTENT_MARKER, settle_sec=3.0
        )
        return self._extract_routes(html)

    # ----- Internal parsing logic, exposed for unit testing -----

    def _extract_routes(self, html: str) -> list[SubsidizedRoute]:
        tree = HTMLParser(html)
        collapsibles = tree.css("div.Collapsible")
        if not collapsibles:
            raise ParserError("No collapsible category blocks found on S7 page")

        # Merge the same route across categories of one program (youth +
        # pensioners + families + ... share the DFO direction list).
        seen: dict[tuple[str, str, str], SubsidizedRoute] = {}

        for block in collapsibles:
            title = block.css_first("div.title")
            inner = block.css_first("div.Collapsible__contentInner")
            if title is None or inner is None:
                continue
            category_id = (title.attrs.get("id") or "").strip()
            mapping = _CATEGORY_MAP.get(category_id)
            if mapping is None:
                logger.debug("S7: unknown category block id=%r — skipped", category_id)
                continue
            program, eligibility = mapping

            for origin_name, destination_name in self._route_pairs(inner):
                origin_iata = CITY_TO_IATA.get(origin_name)
                destination_iata = CITY_TO_IATA.get(destination_name)
                if not origin_iata or not destination_iata:
                    logger.warning(
                        "S7: no IATA code for %s → %s (skipping). Extend CITY_TO_IATA.",
                        origin_name,
                        destination_name,
                    )
                    continue
                key = (origin_iata, destination_iata, program.value)
                existing = seen.get(key)
                if existing is None:
                    seen[key] = SubsidizedRoute(
                        airline_id=self.airline_id,
                        program=program,
                        origin_iata=origin_iata,
                        origin_name=origin_name,
                        destination_iata=destination_iata,
                        destination_name=destination_name,
                        max_price_rub=None,
                        season_periods=[],
                        eligibility=list(eligibility),
                    )
                else:
                    existing.eligibility = sorted(
                        set(existing.eligibility) | set(eligibility),
                        key=lambda e: e.value,
                    )

        routes = list(seen.values())
        if not routes:
            raise ParserError(
                "Parsed 0 routes from S7 page — page structure may have changed"
            )
        logger.info("S7: parsed %d unique routes", len(routes))
        return routes

    @staticmethod
    def _route_pairs(inner) -> list[tuple[str, str]]:  # noqa: ANN001
        """Yield (origin, destination) city-name pairs from route <ul> items.

        Route lists follow the <strong>«Направления, субсидируемые…»</strong>
        marker; any <li> shaped like «Город — Город» is a route row.
        """
        pairs: list[tuple[str, str]] = []
        for li in inner.css("li"):
            text = RouteBuilder.clean(li.text()).replace("\xa0", " ")
            match = S7Parser.parse_route_text(text)
            if match:
                pairs.append(match)
        return pairs

    @staticmethod
    def parse_route_text(text: str) -> tuple[str, str] | None:
        """Parse a single «Город — Город» row. Returns None for other text."""
        match = _ROUTE_RE.match(text)
        return (match.group(1), match.group(2)) if match else None
