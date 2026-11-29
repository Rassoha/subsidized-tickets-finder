"""Nemo.travel GraphQL client — concrete ticket prices per date.

The Nordwind booking engine is Nemo (websky.aero) with a GraphQL API:
  1. an init ``LocationSuggestions(query:"")`` call establishes the session
     cookies,
  2. the ``GetGuestJwt`` mutation issues a guest Bearer token,
  3. ``FlightsMinPricesInPeriod`` returns the price calendar: the minimum
     fare for every date in a window — concrete tickets on concrete dates.

Verified live against n4.websky.aero (2026-11-29); captured response in
``tests/fixtures/nordwind_price_calendar.json``.
"""
from __future__ import annotations

import json
import logging
import random
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

API_URL = "https://n4.websky.aero/graphql/query/nemo"

#: FlightClass enum value used by the booking engine.
_DEFAULT_CLASS = "Economy"


@dataclass(frozen=True, slots=True)
class CalendarEntry:
    """One concrete purchasable offer: a date and its minimum fare.

    ``price_rub is None`` with ``on_sale=True`` — the airline sells tickets
    for this date but publishes the fare only inside the booking flow
    (Уральские deliver dates without prices). ``on_sale=False`` — nothing
    on sale for this date.
    """

    depart_date: date
    price_rub: int | None
    currency: str | None
    info: tuple[str, ...]
    on_sale: bool = True


class NemoError(Exception):
    """The Nemo API returned an unrecoverable response."""


class NemoClient:
    """Async client for the Nemo GraphQL booking API (guest session).

    Several airlines run Nemo with their own GraphQL endpoint:
    Nordwind on ``n4.websky.aero``, «Якутия» on ``r3.websky.aero``.
    """

    def __init__(
        self,
        *,
        api_url: str = API_URL,
        origin_site: str = "https://nordwindairlines.ru",
        timeout: float = 60.0,
        max_retries: int = 3,
    ) -> None:
        self._api_url = api_url
        self._origin_site = origin_site
        self._max_retries = max_retries
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers=self._base_headers(),
        )
        self._token: str | None = None

    def _base_headers(self) -> dict[str, str]:
        return {
            "Origin": self._origin_site,
            "Referer": f"{self._origin_site}/",
            "Accept-Language": "ru",
            "X-Currency": "RUB",
            "Content-Type": "application/json",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
        }

    def _runtime_headers(self) -> dict[str, str]:
        """Per-request headers: event ids mimic the real frontend calls."""
        headers = {
            "x-eventid": str(uuid.uuid4()),
            "requestuid": str(random.randint(10**13, 10**14)),
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def _gql(self, payload: dict) -> dict:
        """POST one GraphQL operation with retry on transient errors."""
        retrying = AsyncRetrying(
            stop=stop_after_attempt(self._max_retries),
            wait=wait_exponential(multiplier=1, min=1, max=8),
            retry=retry_if_exception_type((httpx.TransportError, httpx.TimeoutException)),
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                response = await self._client.post(
                    self._api_url, json=payload, headers=self._runtime_headers()
                )
        if response.status_code != 200:
            raise NemoError(f"HTTP {response.status_code}: {response.text[:200]}")
        data = response.json()
        if data.get("errors"):
            raise NemoError(
                f"GraphQL errors: {json.dumps(data['errors'], ensure_ascii=False)[:300]}"
            )
        return data.get("data") or {}

    async def _ensure_session(self) -> None:
        """Establish session cookies and obtain the guest JWT (once)."""
        if self._token is not None:
            return
        await self._gql({
            "operationName": "Locations",
            "variables": {"parameters": {
                "additionalCities": [],
                "additionalGroups": ["Nearest", "AdditionalCities", "Popular"],
                "query": "",
                "userPosition": None,
                "departureFrom": None,
            }},
            "query": (
                "query Locations($parameters: LocationSuggestionsParameters) "
                "{ LocationSuggestions(parameters: $parameters) { type cities { iata } } }"
            ),
        })
        data = await self._gql({
            "query": "mutation GetGuestJwt { GetGuestJwt { token expiresIn } }",
        })
        self._token = (data.get("GetGuestJwt") or {}).get("token")
        if not self._token:
            raise NemoError("GetGuestJwt returned no token")
        logger.debug("Nemo guest session established")

    async def price_calendar(
        self,
        *,
        origin_iata: str,
        destination_iata: str,
        days: int = 30,
        start: date | None = None,
        passenger_type: str = "ADT",
        passengers: int = 1,
    ) -> list[CalendarEntry]:
        """Minimum fare for every date in ``days`` from ``start`` (today+1).

        Dates without on-sale tickets come back with ``price_rub=None``.
        """
        await self._ensure_session()
        start = start or (date.today() + timedelta(days=1))
        data = await self._gql({
            "operationName": "FlightsMinPricesInPeriod",
            "variables": {"parameters": {
                "segments": [{
                    "date": start.isoformat(),
                    "departure": {"iata": origin_iata.upper()},
                    "arrival": {"iata": destination_iata.upper()},
                }],
                "passengers": [{"passengerType": passenger_type, "count": passengers}],
                "daysCount": days,
                "currency": "RUB",
                "class": _DEFAULT_CLASS,
            }},
            "query": (
                "query FlightsMinPricesInPeriod($parameters: FlightsMinPricesInPeriodParameters!) "
                "{ FlightsMinPricesInPeriod(parameters: $parameters) "
                "{ datesWithLowestPrices { date price { amount currency } info } } }"
            ),
        })
        payload = data.get("FlightsMinPricesInPeriod") or {}
        entries: list[CalendarEntry] = []
        for item in payload.get("datesWithLowestPrices") or []:
            price = item.get("price") or {}
            amount = price.get("amount")
            try:
                depart_date = date.fromisoformat(item["date"])
            except (KeyError, ValueError):
                logger.debug("Skipping malformed calendar entry: %r", item)
                continue
            entries.append(
                CalendarEntry(
                    depart_date=depart_date,
                    price_rub=int(amount) if amount is not None else None,
                    currency=price.get("currency"),
                    info=tuple(item.get("info") or []),
                    # Nemo semantics: a date without a fare is NOT on sale
                    # (window closed / no flights that day).
                    on_sale=amount is not None,
                )
            )
        entries.sort(key=lambda e: e.depart_date)
        logger.info(
            "Nemo calendar %s→%s: %d dates, %d on sale",
            origin_iata, destination_iata, len(entries),
            sum(1 for e in entries if e.price_rub is not None),
        )
        return entries

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> NemoClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()
