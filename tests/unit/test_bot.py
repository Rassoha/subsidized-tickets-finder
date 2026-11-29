"""Unit tests for the Telegram bot layer.

Handlers themselves are thin wrappers around aiogram; the business logic
(city normalization, price parsing, formatting, keyboards, help text, and
the FSM decision helpers) lives in pure functions that are tested here.
"""
from __future__ import annotations

from app.bot.cities import display_city, normalize_city_input
from app.bot.formatters import (
    format_fresh,
    format_routes,
    format_subscriptions,
    parse_price_input,
)
from app.bot.handlers.help import build_help_text
from app.bot.keyboards import (
    CANCEL_CALLBACK,
    program_keyboard,
    subscription_list_keyboard,
)
from app.models.db import SubscriptionModel
from app.models.domain import Program, SeasonPeriod, SubsidizedRoute


class TestCityNormalization:
    def test_russian_city_names(self) -> None:
        assert normalize_city_input("Калининград") == "KGD"
        assert normalize_city_input("минеральные воды") == "MRV"
        assert normalize_city_input("петропавловск-камчатский") == "PKC"

    def test_iata_codes_case_insensitive(self) -> None:
        assert normalize_city_input("kgd") == "KGD"
        assert normalize_city_input(" MOW ") == "MOW"

    def test_unknown_city_returns_none(self) -> None:
        assert normalize_city_input("Атлантида") is None
        assert normalize_city_input("XXX") is None  # valid-looking, unknown
        assert normalize_city_input("") is None
        assert normalize_city_input(None) is None

    def test_display_city_appends_name(self) -> None:
        assert "Калининград" in display_city("KGD")
        assert display_city("XXX") == "XXX"


class TestPriceInput:
    def test_plain_number(self) -> None:
        assert parse_price_input("5000") == 5000
        assert parse_price_input("  5 000 ") == 5000

    def test_skip_words(self) -> None:
        assert parse_price_input("пропустить") is None
        assert parse_price_input("пропустить".upper()) is None
        assert parse_price_input("") is None
        assert parse_price_input(None) is None

    def test_invalid_inputs(self) -> None:
        assert parse_price_input("abc") == "invalid"
        assert parse_price_input("-100") == "invalid"
        assert parse_price_input("0") == "invalid"


def _route(
    origin="KZN",
    dest="VOG",
    price=9000,
    program=Program.REGIONAL,
    airline_id="nordwind",
    transfer=False,
    transfer_via=None,
    season_periods=None,
) -> SubsidizedRoute:
    return SubsidizedRoute(
        airline_id=airline_id,
        program=program,
        origin_iata=origin,
        origin_name="Казань" if origin == "KZN" else origin,
        destination_iata=dest,
        destination_name="Волгоград" if dest == "VOG" else dest,
        max_price_rub=price,
        transfer=transfer,
        transfer_via=transfer_via or [],
        season_periods=season_periods or [],
        eligibility=[],
    )


class TestFormatters:
    def test_format_routes_with_results(self) -> None:
        text = format_routes([_route()], "Header")
        assert "Header" in text
        assert "Казань → Волгоград" in text
        assert "9 000 ₽" in text
        # Routes without declared periods are labelled honestly.
        assert "даты не объявлены перевозчиком" in text

    def test_format_routes_empty(self) -> None:
        assert "Ничего не найдено" in format_routes([], "Header")

    def test_format_routes_priceless_route(self) -> None:
        text = format_routes([_route(price=None)], "Header")
        assert "цена не опубликована" in text

    def test_format_subscriptions_empty(self) -> None:
        assert "нет активных подписок" in format_subscriptions([])

    def test_format_subscriptions_list(self) -> None:
        sub = SubscriptionModel(
            id=7,
            user_id=1,
            origin_iata="LED",
            destination_iata="KGD",
            program_code=None,
            max_price_rub=5000,
        )
        text = format_subscriptions([sub])
        assert "№7" in text
        assert "LED → KGD" in text
        assert "5 000 ₽" in text
        assert "любая программа" in text

    def test_format_subscriptions_specific_program(self) -> None:
        sub = SubscriptionModel(
            id=8,
            user_id=1,
            origin_iata="KZN",
            destination_iata="VOG",
            program_code="kaliningrad",
            max_price_rub=None,
        )
        text = format_subscriptions([sub])
        assert "Перевозки жителей Калининградской области" in text


class TestKeyboards:
    def test_program_keyboard_lists_all_programs(self) -> None:
        keyboard = program_keyboard()
        callback_data = [btn.callback_data for row in keyboard.inline_keyboard for btn in row]
        assert "sub:prog:kaliningrad" in callback_data
        assert "sub:prog:any" in callback_data
        assert CANCEL_CALLBACK in callback_data

    def test_subscription_list_keyboard(self) -> None:
        keyboard = subscription_list_keyboard([3, 12])
        callback_data = [btn.callback_data for row in keyboard.inline_keyboard for btn in row]
        assert callback_data == ["sub:del:3", "sub:del:12"]

    def test_empty_subscription_list_keyboard(self) -> None:
        keyboard = subscription_list_keyboard([])
        assert keyboard.inline_keyboard == []


class TestHelpText:
    def test_help_mentions_programs_and_commands(self) -> None:
        text = build_help_text()
        assert "Программы субсидирования" in text
        assert "Категории льгот" in text
        assert "/subscribe" in text
        assert "/search" in text
        # HTML-formatted: bold tags present, no raw category codes leaked.
        assert "<b>" in text
        assert "youth_under_23" not in text


class TestDispatcher:
    def test_build_dispatcher_includes_all_routers(self) -> None:
        from app.bot.main import build_dispatcher

        dispatcher = build_dispatcher()
        # aiogram stores sub-routers; one per command group, plus the
        # fallback router that must be registered last.
        routers = dispatcher.sub_routers
        assert len(routers) == 8
        from app.bot.handlers.fallback import router as fallback_router

        assert routers[-1] is fallback_router


class TestHtmlSafety:
    """The bot sends HTML-formatted messages: any raw «<word>» in a static
    text would be rejected by Telegram as an unknown tag (regression:
    «/search <город>» broke the /start reply)."""

    def test_welcome_text_has_no_raw_angle_tags(self) -> None:
        from app.bot.handlers.start import WELCOME_TEXT

        assert "<город" not in WELCOME_TEXT
        # The only allowed tags are <b>…</b> used deliberately.
        import re

        stray = [
            m
            for m in re.findall(r"<[^>]+>", WELCOME_TEXT)
            if not m.startswith(("<b>", "</b>"))
        ]
        assert stray == []

    def test_search_usage_text_has_no_raw_angle_tags(self) -> None:
        from app.bot.handlers.search import SEARCH_USAGE_TEXT

        assert "<" not in SEARCH_USAGE_TEXT


class TestRouteGrouping:
    def test_same_direction_and_price_groups_airlines(self) -> None:
        """Government-capped fares are identical across airlines — the bot
        must show one line per direction, not one per airline row."""
        routes = [
            _route(),  # KZN → VOG, 9000, nordwind
            _route(airline_id="aeroflot"),
            _route(airline_id="ural_airlines"),
        ]
        text = format_routes(routes, "Header")
        assert text.count("Казань → Волгоград") == 1
        assert "Nordwind" in text
        assert "Аэрофлот" in text
        assert "Уральские авиалинии" in text

    def test_same_direction_different_programs_not_grouped(self) -> None:
        """The same direction under two programs has different subsidies —
        these are separate offers and must stay separate lines."""
        routes = [
            _route(program=Program.REGIONAL),
            _route(program=Program.KALININGRAD),
        ]
        text = format_routes(routes, "Header")
        assert text.count("Казань → Волгоград") == 2

    def test_same_direction_different_prices_not_grouped(self) -> None:
        routes = [_route(), _route(price=7000)]
        text = format_routes(routes, "Header")
        assert text.count("Казань → Волгоград") == 2

    def test_transfer_note_merged_from_group(self) -> None:
        routes = [_route(transfer=True, transfer_via=["Москвой"])]
        text = format_routes(routes, "Header")
        assert "трансфер" in text

class TestFreshFormatter:
    def test_format_fresh_with_items(self) -> None:
        from datetime import datetime

        text = format_fresh([(_route(), datetime(2026, 11, 29, 18, 30))], "Header")
        assert "Header" in text
        assert "Казань → Волгоград" in text
        assert "9 000 ₽" in text
        assert "18:30 29.11" in text
        assert "Nordwind" in text
        assert "даты не объявлены перевозчиком" in text

    def test_format_fresh_shows_sale_periods_with_now_marker(self) -> None:
        from datetime import date, datetime

        today = date.today()
        route = _route(
            season_periods=[
                SeasonPeriod(start=today, end=today),          # active today
                SeasonPeriod(start=date(today.year, 2, 1), end=date(today.year, 2, 10)),
            ]
        )
        text = format_fresh(
            [(route, datetime(2026, 11, 29, 18, 30))], "Header"
        )
        assert f"{today:%d.%m}–{today:%d.%m} ✅ идёт сейчас" in text
        assert "01.02–10.02" in text

    def test_format_fresh_empty(self) -> None:
        assert "Пока пусто" in format_fresh([], "Header")

    def test_format_fresh_priceless_route(self) -> None:
        text = format_fresh([(_route(price=None), None)], "Header")
        assert "цена не опубликована" in text
        assert "замечен ?" in text
