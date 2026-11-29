"""Unit tests for the Ural WX client and multi-calendar formatting."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
import respx
from httpx import Response

from app.bot.formatters import format_multi_calendar
from app.core.nemo_client import CalendarEntry
from app.core.wx_client import WxClient, WxError

URL = "https://booking.uralairlines.ru/websky/json/get-availability-for-direction"


class TestWxClient:
    @respx.mock
    async def test_availability_parses_live_fixture(self) -> None:
        with open("tests/fixtures/uralairlines_availability.json", encoding="utf-8") as fh:
            fixture = json.load(fh)
        route = respx.post(URL).mock(return_value=Response(200, json=fixture))

        async with WxClient() as wx:
            availability = await wx.availability(
                origin_iata="kgd", destination_iata="MOW"
            )

        assert availability.origin_iata == "KGD"
        assert availability.destination_iata == "MOW"
        assert len(availability.unavailable_dates) == 212
        # the first captured date parses correctly
        assert availability.unavailable_dates[0] == date(2026, 11, 28)
        # request used the form-encoded payload exactly as the real site does
        sent = route.calls.last.request.content.decode()
        assert sent == "origin-city-code=KGD&destination-city-code=MOW"

    @respx.mock
    async def test_calendar_marks_on_sale_dates(self) -> None:
        with open("tests/fixtures/uralairlines_availability.json", encoding="utf-8") as fh:
            fixture = json.load(fh)
        respx.post(URL).mock(return_value=Response(200, json=fixture))
        unavailable = set(
            date(day=int(d.split(".")[0]), month=int(d.split(".")[1]), year=int(d.split(".")[2]))
            for d in fixture["unavailableDates"]
        )

        start = date.today() + timedelta(days=1)
        async with WxClient() as wx:
            entries = await wx.calendar(
                origin_iata="KGD", destination_iata="MOW", days=10, start=start,
            )

        assert len(entries) == 10
        for entry in entries:
            assert entry.price_rub is None
            assert entry.on_sale == (entry.depart_date not in unavailable)

    @respx.mock
    async def test_bad_result_raises(self) -> None:
        respx.post(URL).mock(return_value=Response(200, json={"result": "error"}))
        async with WxClient() as wx:
            with pytest.raises(WxError):
                await wx.availability(origin_iata="KGD", destination_iata="MOW")


def _cal(day: int, price: int | None, on_sale: bool = True):
    return CalendarEntry(
        depart_date=date(2026, 12, day),
        price_rub=price,
        currency="RUB" if price else None,
        info=(),
        on_sale=on_sale,
    )


class TestMultiCalendarOnSaleWithoutPrice:
    def test_on_sale_without_price_rendered(self) -> None:
        results = [
            ("Уральские авиалинии", [_cal(5, None), _cal(6, None), _cal(7, None, on_sale=False)],
             ["Перевозки жителей Калининградской области"]),
        ]
        text = format_multi_calendar(results, "KGD", "MOW", 30)
        assert "🏛 Вид субсидии: Перевозки жителей Калининградской области" in text
        assert "🟡 2 даты в продаже без опубликованной цены" in text
        assert "05.12, 06.12" in text
        assert "цена видна при бронировании" in text
        # the no-sale date must not leak into the on-sale line
        assert "⚪️ ещё 1 дата без продаж" in text

    def test_mixed_engines(self) -> None:
        results = [
            ("Nordwind", [_cal(26, 5189)], ["Перевозки жителей Калининградской области"]),
            ("Уральские авиалинии", [_cal(5, None)], []),
            ("S7", None, []),
        ]
        text = format_multi_calendar(results, "KGD", "MOW", 30)
        assert "26.12 — 5 189 ₽ 🏆" in text
        assert "Уральские авиалинии" in text
        assert "⚠️ движок недоступен" in text
        assert "🏆 Самая дешёвая цена на весь маршрут — 5 189 ₽ на 26.12 у Nordwind" in text
