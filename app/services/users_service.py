"""UserService: Telegram user registration and lookup."""
from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import UserModel
from app.repositories.users_repo import UsersRepository

logger = logging.getLogger(__name__)


class UserService:
    """Thin orchestration over the users repository."""

    def __init__(self, repo: UsersRepository | None = None) -> None:
        self._repo = repo or UsersRepository()

    async def register(
        self,
        session: AsyncSession,
        telegram_id: int,
        *,
        username: str | None = None,
        first_name: str | None = None,
        language_code: str = "ru",
    ) -> UserModel:
        """Register the user on first /start; refresh profile fields later."""
        user = await self._repo.get_or_create(
            session,
            telegram_id,
            username=username,
            first_name=first_name,
            language_code=language_code,
        )
        logger.debug("User registered/refreshed: telegram_id=%s", telegram_id)
        return user

    async def get(
        self, session: AsyncSession, telegram_id: int
    ) -> UserModel | None:
        return await self._repo.get_by_telegram_id(session, telegram_id)

    async def set_blocked(
        self, session: AsyncSession, telegram_id: int, blocked: bool
    ) -> bool:
        return await self._repo.set_blocked(session, telegram_id, blocked)
