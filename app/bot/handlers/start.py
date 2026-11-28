"""Handler for /start — user registration and the welcome message."""
from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message

from app.bot.deps import get_session
from app.services import UserService

logger = logging.getLogger(__name__)
router = Router(name="start")

WELCOME_TEXT = (
    "👋 Привет! Я трекер субсидированных авиабилетов.\n\n"
    "Я слежу за льготными программами авиакомпаний (Nordwind, «Якутия», "
    "Уральские авиалинии, S7, Аэрофлот) и сообщаю о новых маршрутах и ценах.\n\n"
    "Что я умею:\n"
    "/subscribe — подписаться на направление;\n"
    "/subscriptions — список ваших подписок;\n"
    "/search <город> — найти субсидированные маршруты;\n"
    "/help — справка по программам и категориям льгот.\n\n"
    "Вы зарегистрированы — создавайте подписку!"
)


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    async with get_session() as session:
        service = UserService()
        user = await service.register(
            session,
            message.from_user.id,  # type: ignore[union-attr]
            username=message.from_user.username,  # type: ignore[union-attr]
            first_name=message.from_user.first_name,  # type: ignore[union-attr]
        )
        logger.info("/start from telegram_id=%s (user id %s)", user.telegram_id, user.id)
    await message.answer(WELCOME_TEXT)
