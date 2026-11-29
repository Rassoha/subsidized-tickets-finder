"""Handler for /help — programs and eligibility reference."""
from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from app.repositories.reference_repo import PROGRAM_CATALOG
from app.services.notifications_service import _ELIGIBILITY_LABELS

logger = logging.getLogger(__name__)
router = Router(name="help")

_HELP_HEADER = (
    "ℹ️ Справка по субсидированным перевозкам\n\n"
    "<b>Программы субсидирования:</b>\n"
)

_CATEGORIES_BLOCK = (
    "\n<b>Категории льгот:</b>\n{categories}\n\n"
    "<b>Команды:</b>\n"
    "/subscribe — подписка на направление;\n"
    "/subscriptions — список подписок;\n"
    "/search &lt;город&gt; — поиск маршрутов из города.\n\n"
    "Цены и маршруты обновляются каждые 30 минут с сайтов авиакомпаний."
)


def build_help_text() -> str:
    """Assemble the help message (pure function, unit-tested)."""
    lines = [_HELP_HEADER]
    for _, (title, description, _) in sorted(
        PROGRAM_CATALOG.items(), key=lambda kv: kv[1][0]
    ):
        lines.append(f"🏛 <b>{title}</b>\n{description}\n")
    categories = "\n".join(
        f"• {label}" for label in _ELIGIBILITY_LABELS.values()
    )
    lines.append(_CATEGORIES_BLOCK.format(categories=categories))
    return "\n".join(lines)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    logger.info("/help from telegram_id=%s", message.from_user.id)
    await message.answer(build_help_text(), disable_web_page_preview=True)
