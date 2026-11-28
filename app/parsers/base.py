"""Abstract base class for airline parsers.

Every concrete parser (Nordwind, Yakutia, Ural Airlines, ...) implements the
same interface. This allows the service layer to:

  - iterate over all airlines uniformly
  - diff the latest parse result against the previous run
  - swap parser implementations without touching business logic

The interface is intentionally minimal:

  - ``fetch_routes()`` returns the static list of subsidized routes declared
    on the airline's public page. This is cheap and rarely changes.
  - ``check_availability()`` queries the booking flow for a specific date.
    This is expensive and rate-limited; left as a stub for the coursework scope.
"""
from __future__ import annotations

import abc
import logging
from datetime import UTC, date, datetime
from urllib.parse import urlparse

from app.core.http import HttpClient
from app.models.domain import AirlineInfo, AvailabilitySnapshot, ParseResult, SubsidizedRoute

logger = logging.getLogger(__name__)


class AirlineParser(abc.ABC):
    """Abstract parser for one airline's subsidized tickets page."""

    #: Stable identifier of the airline; subclasses MUST override.
    airline_id: str = ""

    #: Version of the parser implementation (bump when parsing logic changes).
    #: Used in ``ParseResult`` to invalidate cached data after parser upgrades.
    parser_version: str = "0.1.0"

    def __init__(self, http: HttpClient | None = None) -> None:
        if not self.airline_id:
            raise ValueError(f"{type(self).__name__}.airline_id must be set")
        self._http = http or HttpClient()

    @abc.abstractmethod
    def airline_info(self) -> AirlineInfo:
        """Return static information about the airline (id, name, IATA, URL)."""

    @abc.abstractmethod
    async def fetch_routes(self) -> list[SubsidizedRoute]:
        """Fetch the full list of subsidized routes from the airline's page.

        Returns:
            A list of ``SubsidizedRoute`` objects. The list is the authoritative
            snapshot of what the airline currently publishes — callers compute
            diffs against previous snapshots.

        Raises:
            ``httpx.HTTPError``: if the page cannot be fetched after retries.
            ``ParserError``: if the page was fetched but could not be parsed.
        """

    async def check_availability(
        self,
        origin_iata: str,
        destination_iata: str,
        depart_date: date,
    ) -> AvailabilitySnapshot:
        """Check whether tickets are available for a specific date.

        Default implementation raises ``NotImplementedError``. Concrete parsers
        override this when they have a reliable way to query the booking flow.

        For the coursework scope, ``fetch_routes`` is enough — it already tells
        us which routes are currently open for subsidized sales.
        """
        raise NotImplementedError(
            f"{type(self).__name__}.check_availability is not implemented"
        )

    async def parse(self) -> ParseResult:
        """Run a full parse cycle and return a stamped ``ParseResult``.

        This is the entry point used by the scheduler. Subclasses normally do
        not need to override it — they implement ``fetch_routes`` instead.
        """
        info = self.airline_info()
        logger.info("Fetching subsidized routes for %s", info.name)
        routes = await self.fetch_routes()
        return ParseResult(
            airline_id=self.airline_id,
            fetched_at=datetime.now(UTC),
            routes=routes,
            parser_version=self.parser_version,
            source_url=info.subsidies_page_url,
        )

    async def aclose(self) -> None:
        """Release resources (HTTP client) owned by this parser.

        Subclasses may replace the transport (``_http = None``) and override
        ``aclose`` — the base implementation only closes what it owns.
        """
        if self._http is not None:
            await self._http.aclose()

    async def __aenter__(self) -> AirlineParser:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    # ----- Shared helpers used by concrete parsers -----

    def _source_url(self) -> str:
        """Convenience accessor — the URL the parser is configured to fetch."""
        return str(self.airline_info().subsidies_page_url)

    @staticmethod
    def _host(url: str) -> str:
        """Return the host of a URL, used to attribute ``source_url``."""
        return urlparse(url).netloc


class ParserError(Exception):
    """Raised when a parser cannot make sense of the fetched page.

    Distinct from ``httpx.HTTPError`` (network failure) — a ``ParserError``
    means we got the bytes but the structure is unexpected. This usually
    indicates the airline has changed their HTML and the parser needs updating.
    """


class RouteBuilder:
    """Helper for building ``SubsidizedRoute`` objects from raw text fields.

    Common pain points the builder smooths over:
      - trimming whitespace and non-breaking spaces
      - normalizing city names to title case
      - parsing season periods from human-readable strings like "01.01 – 30.04"
    """

    @staticmethod
    def clean(text: str | None) -> str:
        if not text:
            return ""
        # Replace NBSP and other whitespace variants with regular spaces.
        return " ".join(text.replace("\xa0", " ").split()).strip()

    @staticmethod
    def parse_season_periods(
        text: str,
        year: int,
    ) -> list[tuple[date, date]]:
        """Parse strings like '01.01 – 30.04; 01.10 – 25.10' into date pairs.

        Also supports Russian textual form like 'с 1 января по 30 ноября'
        (used by Nordwind for the Kaliningrad program) and mixed forms.

        Returns a list of (start, end) tuples. Malformed segments are skipped
        with a debug log — a single bad period should not kill the whole parse.
        """
        if not text:
            return []
        text = text.strip()

        # First, try the Russian textual form: "с 1 января по 30 ноября"
        ru_periods = _parse_russian_period(text, year)
        if ru_periods:
            return ru_periods

        # Otherwise, parse numeric form: "01.01 – 30.04; 01.10 – 25.10"
        results: list[tuple[date, date]] = []
        for segment in text.split(";"):
            segment = segment.replace("—", "-").replace("–", "-").strip()
            if not segment:
                continue
            parts = [p.strip() for p in segment.split("-") if p.strip()]
            if len(parts) != 2:
                logger.debug("Skipping malformed season segment: %r", segment)
                continue
            try:
                start = _parse_dmy(parts[0], year)
                end = _parse_dmy(parts[1], year)
                if start and end:
                    results.append((start, end))
            except ValueError:
                logger.debug("Skipping unparseable season segment: %r", segment)
        return results


def _parse_dmy(s: str, year: int) -> date | None:
    """Parse a date in DD.MM or DD.MM.YYYY format.

    If the year is omitted (two-component form), the provided ``year`` argument
    is used. This is the common case for season periods on airline pages: they
    are usually written as "01.01 – 30.04" with the year implied.
    """
    parts = s.split(".")
    if len(parts) == 2:
        day, month = (int(p) for p in parts)
        return date(year, month, day)
    if len(parts) == 3:
        day, month, yr = (int(p) for p in parts)
        if yr < 100:
            yr = year
        return date(yr, month, day)
    return None


# Russian month names → month numbers. Includes both nominative and genitive
# case, since airline pages may use either ("1 январь" vs "1 января").
_RU_MONTHS: dict[str, int] = {
    "январь": 1, "января": 1,
    "февраль": 2, "февраля": 2,
    "март": 3, "марта": 3,
    "апрель": 4, "апреля": 4,
    "май": 5, "мая": 5,
    "июнь": 6, "июня": 6,
    "июль": 7, "июля": 7,
    "август": 8, "августа": 8,
    "сентябрь": 9, "сентября": 9,
    "октябрь": 10, "октября": 10,
    "ноябрь": 11, "ноября": 11,
    "декабрь": 12, "декабря": 12,
}


def _parse_russian_period(text: str, year: int) -> list[tuple[date, date]]:
    """Parse a Russian textual season period.

    Recognised forms (case-insensitive):
      - "с 1 января по 30 ноября"
      - "с 1 января по 30 ноября; с 1 сентября по 31 декабря"
      - "1 января - 30 ноября"  (also handled as a fallback)

    Returns an empty list if the input does not match the expected form.
    """
    import re

    results: list[tuple[date, date]] = []
    # Split on ';' to handle multi-period strings.
    for segment in text.split(";"):
        segment = segment.strip().lower()
        if not segment:
            continue
        # Pattern: optional "с", day, month name, "по" or "-", day, month name
        match = re.search(
            r"(?:с\s+)?(\d{1,2})\s+([а-яё]+)\s+(?:по|-|–|—)\s+(\d{1,2})\s+([а-яё]+)",
            segment,
        )
        if not match:
            continue
        d1, m1_name, d2, m2_name = match.groups()
        m1 = _RU_MONTHS.get(m1_name)
        m2 = _RU_MONTHS.get(m2_name)
        if not m1 or not m2:
            logger.debug(
                "Russian period: unknown month name in %r (got %r, %r)",
                segment, m1_name, m2_name,
            )
            continue
        try:
            start = date(year, m1, int(d1))
            end = date(year, m2, int(d2))
            results.append((start, end))
        except ValueError:
            logger.debug("Russian period: invalid date in %r", segment)
    return results
