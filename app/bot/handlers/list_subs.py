"""Handlers for /subscriptions — list and delete active subscriptions."""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.bot.deps import get_session
from app.bot.formatters import format_subscriptions
from app.bot.keyboards import subscription_list_keyboard
from app.services import SubscriptionsService

logger = logging.getLogger(__name__)
router = Router(name="list_subs")


async def _render(session, telegram_id: int) -> tuple[str, object]:
    service = SubscriptionsService()
    subs = await service.list_for_user(session, telegram_id)
    return format_subscriptions(subs), subscription_list_keyboard([s.id for s in subs])


@router.message(Command("subscriptions"))
async def cmd_subscriptions(message: Message) -> None:
    logger.info("/subscriptions from telegram_id=%s", message.from_user.id)
    async with get_session() as session:
        text, keyboard = await _render(
            session, message.from_user.id  # type: ignore[union-attr]
        )
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("sub:del:"))
async def delete_subscription(callback: CallbackQuery) -> None:
    raw = callback.data.removeprefix("sub:del:")
    try:
        subscription_id = int(raw)
    except ValueError:
        await callback.answer("Некорректный идентификатор подписки")
        return

    async with get_session() as session:
        service = SubscriptionsService()
        ok = await service.deactivate(
            session,
            telegram_id=callback.from_user.id,
            subscription_id=subscription_id,
        )
        if ok:
            text, keyboard = await _render(session, callback.from_user.id)
        else:
            text, keyboard = None, None

    if ok:
        await callback.message.edit_text(text, reply_markup=keyboard)
        await callback.answer("Подписка удалена")
        logger.info(
            "Deleted subscription %s for telegram_id=%s",
            subscription_id,
            callback.from_user.id,
        )
    else:
        await callback.answer("Подписка не найдена (уже удалена?)")
