"""Handler for /search — find subsidized routes from a city.

Usage:
    /search Калининград        — all routes from the city;
    /search KGD Москва         — routes between two cities.
"""
from __future__ import annotations

import html
import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.bot.cities import display_city, normalize_city_input
from app.bot.deps import get_session
from app.bot.formatters import format_routes
from app.services import RoutesService

logger = logging.getLogger(__name__)
router = Router(name="search")

#: Usage hint. No raw angle brackets: the bot sends HTML-formatted messages,
#: and a stray «<город>» is rejected by Telegram as an unknown tag.
SEARCH_USAGE_TEXT = (
    "Использование: /search город_вылета [город_прибытия]\n"
    "Например: /search Калининград или /search KGD Москва"
)


@router.message(Command("search"))
async def cmd_search(message: Message, command: CommandObject) -> None:
    args = (command.args or "").split()
    if not args:
        await message.answer(SEARCH_USAGE_TEXT)
        return

    origin = normalize_city_input(args[0])
    if origin is None:
        await message.answer(
            f"Не знаю город «{html.escape(args[0])}». "
            "Отправьте название города или IATA-код."
        )
        return
    destination = normalize_city_input(args[1]) if len(args) > 1 else None
    if len(args) > 1 and destination is None:
        await message.answer(
            f"Не знаю город прибытия «{html.escape(args[1])}». "
            "Отправьте название или IATA-код."
        )
        return

    async with get_session() as session:
        routes_service = RoutesService()
        routes, total = await routes_service.search(
            session,
            origin_iata=origin,
            destination_iata=destination,
        )
    logger.info(
        "/search from telegram_id=%s: %s→%s → %d routes",
        message.from_user.id,  # type: ignore[union-attr]
        origin,
        destination or "any",
        total,
    )

    header_parts = [f"🔍 Маршруты из {display_city(origin)}"]
    if destination:
        header_parts.append(f"в {display_city(destination)}")
    header_parts.append(f"— найдено: {total}")
    header = " ".join(header_parts)
    await message.answer(format_routes(routes, header))
