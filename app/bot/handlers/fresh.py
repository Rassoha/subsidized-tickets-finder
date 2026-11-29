"""Handler for /fresh — tickets that are being born right now.

Shows the routes the parsers discovered most recently (``first_seen_at``
desc). After every parse cycle, genuinely new routes bubble to the top;
subscribers additionally get personal notifications without asking.
"""
from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from app.bot.deps import get_session
from app.bot.formatters import format_fresh
from app.services import RoutesService

logger = logging.getLogger(__name__)
router = Router(name="fresh")

FRESH_HEADER = "🆕 Свежие билеты — маршруты, замеченные парсерами последними:"


@router.message(Command("fresh"))
@router.message(Command("new"))
async def cmd_fresh(message: Message) -> None:
    logger.info("/fresh from telegram_id=%s", message.from_user.id)
    async with get_session() as session:
        items = await RoutesService().recent(session, limit=15)
    await message.answer(format_fresh(items, FRESH_HEADER))
