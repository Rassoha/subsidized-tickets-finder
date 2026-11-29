"""Unit tests for the Nemo GraphQL client and the price-calendar formatter.

The HTTP layer is mocked with respx; the fixture is the real response
captured live (tests/fixtures/nordwind_price_calendar.json).
"""
from __future__ import annotations

import json
from datetime import date

import pytest
import respx
from httpx import Response

from app.bot.formatters import format_multi_calendar, format_price_calendar
from app.core.nemo_client import NemoClient, NemoError

API_URL = "https://n4.websky.aero/graphql/query/nemo"


def _fixture_payload() -> dict:
    return json.load(open("tests/fixtures/nordwind_price_calendar.json", encoding="utf-8"))


class TestNemoClientParsing:
    @respx.mock
    async def test_price_calendar_parses_live_fixture(self) -> None:
        fixture = _fixture_payload()
        route = respx.post(API_URL).mock(side_effect=lambda request: Response(
            200, json={"data": {"LocationSuggestions": []}},
        ))

        def side_effect(request):
            payload = json.loads(request.content)
            if "GetGuestJwt" in payload.get("query", ""):
                jwt = {"GetGuestJwt": {"token": "jwt-1", "expiresIn": 99}}
                return Response(200, json={"data": jwt})
            if "FlightsMinPricesInPeriod" in payload.get("query", ""):
                return Response(200, json=fixture)
            return Response(200, json={"data": {"LocationSuggestions": []}})

        route.side_effect = side_effect

        async with NemoClient() as nemo:
            entries = await nemo.price_calendar(
                origin_iata="kgd", destination_iata="MOW", days=30,
            )

        # fixture has 30 dates
        assert len(entries) == 30
        on_sale = [e for e in entries if e.price_rub is not None]
        assert on_sale, "fixture contains on-sale dates (late December)"
        for entry in on_sale:
            assert entry.currency == "RUB"
        # sorted by date
        dates = [e.depart_date for e in entries]
        assert dates == sorted(dates)
        # origin/destination normalized to upper case in the request
        last_call = json.loads(route.calls.last.request.content)
        segment = last_call["variables"]["parameters"]["segments"][0]
        assert segment["departure"] == {"iata": "KGD"}
        assert segment["arrival"] == {"iata": "MOW"}
        assert last_call["variables"]["parameters"]["daysCount"] == 30

    @respx.mock
    async def test_graphql_errors_raise_nemo_error(self) -> None:
        respx.post(API_URL).mock(return_value=Response(
            200, json={"errors": [["Auth required for secondary operations"]]},
        ))
        async with NemoClient() as nemo:
            with pytest.raises(NemoError):
                await nemo.price_calendar(origin_iata="KGD", destination_iata="MOW")

    @respx.mock
    async def test_http_error_raises_nemo_error(self) -> None:
        respx.post(API_URL).mock(return_value=Response(500, json={"oops": True}))
        async with NemoClient() as nemo:
            with pytest.raises(NemoError):
                await nemo.price_calendar(origin_iata="KGD", destination_iata="MOW")


def _entry(day: int, price: int | None):
    from app.core.nemo_client import CalendarEntry

    return CalendarEntry(
        depart_date=date(2026, 12, day),
        price_rub=price,
        currency="RUB" if price else None,
        info=(),
    )


def _cal(day: int, price: int | None, on_sale: bool = True):
    from app.core.nemo_client import CalendarEntry

    return CalendarEntry(
        depart_date=date(2026, 12, day),
        price_rub=price,
        currency="RUB" if price else None,
        info=(),
        on_sale=on_sale,
    )


class TestPriceCalendarFormatter:
    def test_on_sale_dates_with_cheapest_mark(self) -> None:
        text = format_price_calendar(
            [_entry(26, 5189), _entry(28, 4289), _entry(27, 5249)],
            "KGD", "MOW", 30,
        )
        assert "Билеты KGD → MOW" in text
        assert "28.12 — 4 289 ₽ 🏆 самый дешёвый" in text
        assert "26.12 — 5 189 ₽" in text
        assert "Самая дешёвая цена — 4 289 ₽ на 28.12" in text

    def test_no_sale_dates_summarized(self) -> None:
        text = format_price_calendar(
            [_entry(1, None), _entry(2, None), _entry(3, 5000)],
            "KGD", "MOW", 30,
        )
        assert "Ещё 2 дат без билетов в продаже" in text
        assert "3.12" in text or "03.12" in text

    def test_all_dates_without_sales(self) -> None:
        text = format_price_calendar(
            [_entry(1, None), _entry(2, None)], "KGD", "MOW", 30,
        )
        assert "билетов в продаже нет" in text

    def test_empty_calendar(self) -> None:
        assert "Не удалось получить цены" in format_price_calendar([], "KGD", "MOW", 30)

class TestMultiCalendarFormatter:
    def test_merges_airlines_and_marks_global_cheapest(self) -> None:
        results = [
            (
                "Nordwind",
                [_entry(26, 5189), _entry(28, 4289)],
                ["Перевозки жителей Калининградской области"],
            ),
            ("«Якутия»", [_entry(5, 20500)], ["Перевозки жителей ДФО"]),
        ]
        text = format_multi_calendar(results, "KGD", "MOW", 30)
        assert "✈️ Nordwind" in text and "✈️ «Якутия»" in text
        assert "🏛 Вид субсидии: Перевозки жителей Калининградской области" in text
        assert "🏛 Вид субсидии: Перевозки жителей ДФО" in text
        assert "26.12 — 5 189 ₽" in text
        assert "05.12 — 20 500 ₽" in text
        assert "🏆 Самая дешёвая цена на весь маршрут — 4 289 ₽ на 28.12 у Nordwind" in text

    def test_missing_subsidy_is_declared(self) -> None:
        results = [("Nordwind", [_entry(26, 5189)], [])]
        text = format_multi_calendar(results, "AAA", "MOW", 30)
        assert "вид субсидии не заявлен в отслеживаемых маршрутах" in text

    def test_engine_failure_rendered_as_note(self) -> None:
        results = [
            ("Nordwind", None, []),
            ("«Якутия»", [_entry(7, 21000)], ["Перевозки жителей ДФО"]),
        ]
        text = format_multi_calendar(results, "YKS", "MOW", 30)
        assert "движок недоступен" in text
        assert "✈️ «Якутия»" in text

    def test_all_engines_empty_gives_hint(self) -> None:
        results = [
            ("Nordwind", [_cal(1, None, on_sale=False)], ["Региональная программа"]),
            ("«Якутия»", [_cal(2, None, on_sale=False)], []),
            ("Уральские авиалинии", [_cal(3, None, on_sale=False)], []),
        ]
        text = format_multi_calendar(results, "HTA", "MOW", 30)
        assert "ни один подключённый движок" in text.lower()
        assert "S7 и Аэрофлота" in text
