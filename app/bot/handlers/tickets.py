"""Handler for /tickets — concrete tickets on concrete dates.

Queries the airline's booking engine (Nemo GraphQL API) for the minimum
fare on every date in the requested window — the actual purchasable
offers, not the declared season table.

Usage:
    /tickets Калининград Москва         — prices for the next 30 days;
    /tickets KGD MOW 14                 — shorter window.
"""
from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.bot.cities import normalize_city_input
from app.bot.formatters import format_price_calendar
from app.core.nemo_client import NemoClient, NemoError

logger = logging.getLogger(__name__)
router = Router(name="tickets")

TICKETS_USAGE_TEXT = (
    "Использование: /tickets город_вылета город_прибытия [дней]\n"
    "Например: /tickets Калининград Москва или /tickets KGD MOW 14"
)

#: Cap the window: each extra day is one calendar date from the airline.
MAX_DAYS = 60


@router.message(Command("tickets"))
async def cmd_tickets(message: Message, command: CommandObject) -> None:
    args = (command.args or "").split()
    if len(args) < 2:
        await message.answer(TICKETS_USAGE_TEXT)
        return

    origin = normalize_city_input(args[0])
    if origin is None:
        await message.answer(
            f"Не знаю город «{args[0]}». Отправьте название города или IATA-код."
        )
        return
    destination = normalize_city_input(args[1])
    if destination is None:
        await message.answer(
            f"Не знаю город прибытия «{args[1]}». Отправьте название или IATA-код."
        )
        return
    days = 30
    if len(args) > 2:
        try:
            days = max(1, min(int(args[2]), MAX_DAYS))
        except ValueError:
            await message.answer(
                f"«{args[2]}» — не число дней. Пример: /tickets KGD MOW 14"
            )
            return

    logger.info(
        "/tickets from telegram_id=%s: %s→%s days=%s",
        message.from_user.id,  # type: ignore[union-attr]
        origin, destination, days,
    )
    await message.answer("🔎 Запрашиваю календарь цен у авиакомпании…")

    try:
        async with NemoClient() as nemo:
            entries = await nemo.price_calendar(
                origin_iata=origin,
                destination_iata=destination,
                days=days,
            )
    except NemoError as exc:
        logger.warning("Nemo calendar failed: %s", exc)
        await message.answer(
            "⚠️ Авиакомпания не отдала календарь цен. Попробуйте позже."
        )
        return

    on_sale = [e for e in entries if e.price_rub is not None]
    if on_sale:
        await message.answer(
            format_price_calendar(entries, origin, destination, days)
        )
        return

    # Empty calendar: most likely the direction is served by another airline
    # (the booking-engine integration currently covers Nordwind only).
    other_airlines = await _airlines_for_direction(origin, destination)
    hint = ""
    if other_airlines:
        hint = (
            f"\n\nℹ️ Этот маршрут выполняют: {', '.join(other_airlines)}. "
            f"Их календарь билетов пока не подключён — попробуйте направление "
            f"Nordwind, например /tickets Калининград Москва."
        )
    else:
        hint = (
            "\n\nℹ️ В отслеживаемых маршрутах это направление не найдено — "
            "возможно, окно продаж ещё не открыто."
        )
    await message.answer(
        "⚪️ Билетов в продаже на ближайшие даты не найдено." + hint
    )


async def _airlines_for_direction(origin: str, destination: str) -> list[str]:
    """Airline display names currently serving this direction (from our DB)."""
    from app.bot.deps import get_session
    from app.bot.formatters import AIRLINE_NAMES
    from app.services import RoutesService

    async with get_session() as session:
        routes, _ = await RoutesService().search(
            session, origin_iata=origin, destination_iata=destination
        )
    seen: list[str] = []
    for route in routes:
        name = AIRLINE_NAMES.get(route.airline_id, route.airline_id)
        if name not in seen:
            seen.append(name)
    return seen
