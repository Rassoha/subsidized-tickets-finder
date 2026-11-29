"""Fallback handler: the bot never stays silent.

Any text that does not match a command and is not part of an active dialog
gets a hint with the available commands. This closes the «user types a city
outside the dialog and gets nothing» trap (a restart also wipes FSM state,
which used to produce exactly that silence).
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import Message

logger = logging.getLogger(__name__)
router = Router(name="fallback")

FALLBACK_TEXT = (
    "🤖 Не понял сообщение. Что можно сделать:\n\n"
    "/subscribe — подписаться на направление;\n"
    "/subscriptions — список ваших подписок;\n"
    "/search город — найти субсидированные маршруты;\n"
    "/fresh — билеты, которые появились только что;\n"
    "/help — справка по программам и категориям льгот.\n\n"
    "Например: /search Калининград"
)


@router.message(F.text & ~F.text.startswith("/"))
async def fallback(message: Message) -> None:
    logger.info(
        "Unmatched text from telegram_id=%s: %r",
        message.from_user.id,  # type: ignore[union-attr]
        (message.text or "")[:60],
    )
    await message.answer(FALLBACK_TEXT)
