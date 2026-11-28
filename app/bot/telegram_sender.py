"""Telegram message sender used by the notification pipeline.

Lives in ``app.bot`` (it owns the bot token and aiogram), but is imported
by the Celery worker — one shared implementation for both entry points.
"""
from __future__ import annotations

import logging

from app.core.config import settings

logger = logging.getLogger(__name__)


async def send_telegram_message(telegram_id: int, text: str) -> bool:
    """Deliver one message; returns True only on a confirmed send.

    Any Telegram failure (blocked user, network error, flood wait) is caught:
    the journal marks the attempt ``failed`` and the pipeline continues.
    """
    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    bot = Bot(
        token=settings.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    try:
        await bot.send_message(chat_id=telegram_id, text=text)
        logger.info("Sent notification to telegram_id=%s", telegram_id)
        return True
    except Exception as exc:
        logger.warning(
            "Failed to send to telegram_id=%s: %s: %s",
            telegram_id,
            type(exc).__name__,
            exc,
        )
        return False
    finally:
        await bot.session.close()
