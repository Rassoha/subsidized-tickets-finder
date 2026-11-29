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

    await message.answer(
        format_price_calendar(entries, origin, destination, days)
    )
