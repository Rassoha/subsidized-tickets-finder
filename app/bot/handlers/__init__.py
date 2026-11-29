"""Bot handlers package: one router per command."""
from __future__ import annotations

from aiogram import Router

from app.bot.handlers.fallback import router as fallback_router
from app.bot.handlers.fresh import router as fresh_router
from app.bot.handlers.help import router as help_router
from app.bot.handlers.list_subs import router as list_subs_router
from app.bot.handlers.search import router as search_router
from app.bot.handlers.start import router as start_router
from app.bot.handlers.subscribe import router as subscribe_router
from app.bot.handlers.tickets import router as tickets_router


def all_routers() -> list[Router]:
    """Routers in registration order (command handlers first)."""
    return [
        start_router,
        help_router,
        subscribe_router,
        list_subs_router,
        search_router,
        tickets_router,
        fresh_router,
        fallback_router,  # must stay last: catches everything unmatched
    ]


__all__ = [
    "all_routers",
    "fallback_router",
    "fresh_router",
    "help_router",
    "list_subs_router",
    "search_router",
    "start_router",
    "subscribe_router",
    "tickets_router",
]
