"""Repository for Telegram users."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import UserModel


class UsersRepository:
    """CRUD for ``users``. Registration is by Telegram id, upsert-style."""

    async def get_by_telegram_id(
        self, session: AsyncSession, telegram_id: int
    ) -> UserModel | None:
        stmt = select(UserModel).where(UserModel.telegram_id == telegram_id)
        return await session.scalar(stmt)

    async def get_by_id(
        self, session: AsyncSession, user_id: int
    ) -> UserModel | None:
        return await session.get(UserModel, user_id)

    async def get_or_create(
        self,
        session: AsyncSession,
        telegram_id: int,
        *,
        username: str | None = None,
        first_name: str | None = None,
        language_code: str = "ru",
    ) -> UserModel:
        """Return the user, creating a record on first contact with the bot."""
        user = await self.get_by_telegram_id(session, telegram_id)
        if user is not None:
            # Refresh profile fields that the user may have changed in Telegram.
            user.username = username
            user.first_name = first_name
            return user

        user = UserModel(
            telegram_id=telegram_id,
            username=username,
            first_name=first_name,
            language_code=language_code,
        )
        session.add(user)
        await session.flush()
        return user

    async def set_blocked(
        self, session: AsyncSession, telegram_id: int, blocked: bool
    ) -> bool:
        """Mark a user as blocked/unblocked. Returns True if the user exists."""
        user = await self.get_by_telegram_id(session, telegram_id)
        if user is None:
            return False
        user.is_blocked = blocked
        await session.flush()
        return True

    async def count(self, session: AsyncSession) -> int:
        return int(
            await session.scalar(select(func.count()).select_from(UserModel)) or 0
        )
