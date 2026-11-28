"""Telegram bot entrypoint (aiogram 3.x, long polling).

Run locally:
    python -m app.bot.main

In production the bot container runs this module; the Celery worker calls
``app.bot.telegram_sender.send_telegram_message`` independently, so
notifications work whether or not the polling process is up.
"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from app.core.config import settings

logger = logging.getLogger(__name__)


def build_dispatcher() -> Dispatcher:
    """Assemble the dispatcher with all routers (unit-testable)."""
    from app.bot.handlers import all_routers

    dispatcher = Dispatcher(storage=MemoryStorage())
    for router in all_routers():
        dispatcher.include_router(router)
    return dispatcher


async def run() -> None:
    logging.basicConfig(level=settings.app_log_level)
    if settings.telegram_bot_token == "CHANGE_ME" or not settings.telegram_bot_token:
        logger.error(
            "TELEGRAM_BOT_TOKEN is not configured — set it in .env (see .env.example)"
        )
        raise SystemExit(1)

    bot = Bot(
        token=settings.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = build_dispatcher()

    logger.info("Starting bot polling…")
    await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()


def main() -> None:
    try:
        asyncio.run(run())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped")


if __name__ == "__main__":
    main()
