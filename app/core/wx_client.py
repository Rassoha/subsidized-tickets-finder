"""Ural Airlines booking-engine client (Nemo WX JSON variant).

booking.uralairlines.ru runs the websky WX engine with a simple JSON API.
The availability endpoint is open — no session, no captcha:

    POST /websky/json/get-availability-for-direction
    Content-Type: application/x-www-form-urlencoded
    origin-city-code=KGD&destination-city-code=MOW
    → {"result": "ok", "unavailableDates": ["28.11.2026", ...]}

Everything NOT in ``unavailableDates`` is a date with tickets on sale
(the engine publishes fares only inside the booking flow, so dates come
back without prices — the bot says «цена при бронировании»).

Verified live against booking.uralairlines.ru (2026-11-29); captured
response in ``tests/fixtures/uralairlines_availability.json``.
"""
from __future__ import annotations

import logging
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

AVAILABILITY_URL = (
    "https://booking.uralairlines.ru/websky/json/get-availability-for-direction"
)

_BASE_HEADERS = {
    "Origin": "https://booking.uralairlines.ru",
    "Referer": "https://booking.uralairlines.ru/websky/",
    "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
    "X-Requested-With": "XMLHttpRequest",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}


class WxError(Exception):
    """The WX engine returned an unrecoverable response."""


@dataclass(frozen=True, slots=True)
class WxAvailability:
    origin_iata: str
    destination_iata: str
    unavailable_dates: tuple[date, ...]

    def is_on_sale(self, day: date) -> bool:
        return day not in self.unavailable_dates


class WxClient:
    """Async client for the Ural Airlines WX JSON endpoints."""

    def __init__(self, *, timeout: float = 30.0, max_retries: int = 3) -> None:
        self._max_retries = max_retries
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout), headers=_BASE_HEADERS
        )

    async def availability(
        self, *, origin_iata: str, destination_iata: str
    ) -> WxAvailability:
        """Fetch the direction-wide unavailable-dates map."""
        retrying = AsyncRetrying(
            stop=stop_after_attempt(self._max_retries),
            wait=wait_exponential(multiplier=1, min=1, max=8),
            retry=retry_if_exception_type((httpx.TransportError, httpx.TimeoutException)),
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                response = await self._client.post(
                    AVAILABILITY_URL,
                    data={
                        "origin-city-code": origin_iata.upper(),
                        "destination-city-code": destination_iata.upper(),
                    },
                )
        if response.status_code != 200:
            raise WxError(f"HTTP {response.status_code}: {response.text[:200]}")
        payload = response.json()
        if payload.get("result") != "ok":
            raise WxError(f"Unexpected result: {payload}")

        unavailable: list[date] = []
        for raw in payload.get("unavailableDates") or []:
            try:
                day, month, year = (int(p) for p in raw.split("."))
                unavailable.append(date(year, month, day))
            except (ValueError, AttributeError):
                logger.debug("Skipping malformed unavailable date: %r", raw)
        logger.info(
            "WX availability %s→%s: %d unavailable dates",
            origin_iata, destination_iata, len(unavailable),
        )
        return WxAvailability(
            origin_iata=origin_iata.upper(),
            destination_iata=destination_iata.upper(),
            unavailable_dates=tuple(unavailable),
        )

    async def calendar(
        self,
        *,
        origin_iata: str,
        destination_iata: str,
        days: int = 30,
        start: date | None = None,
    ) -> list:
        """Calendar entries for the window: on-sale dates without prices.

        Mirrors ``NemoClient.price_calendar`` shape so the bot treats both
        engines uniformly.
        """
        availability = await self.availability(
            origin_iata=origin_iata, destination_iata=destination_iata
        )
        start = start or (date.today() + timedelta(days=1))
        from app.core.nemo_client import CalendarEntry

        entries = []
        for offset in range(days):
            day = start + timedelta(days=offset)
            on_sale = availability.is_on_sale(day)
            entries.append(
                CalendarEntry(
                    depart_date=day,
                    price_rub=None,  # WX availability carries no fares
                    currency=None,
                    info=(),
                    on_sale=on_sale,
                )
            )
        on_sale_count = sum(1 for e in entries if e.on_sale)
        logger.info(
            "WX calendar %s→%s: %d dates, %d on sale",
            origin_iata, destination_iata, len(entries), on_sale_count,
        )
        return entries

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> WxClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()
