"""SubscriptionService: create / deactivate / list user subscriptions."""
from __future__ import annotations

import logging
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import SubscriptionModel, UserModel
from app.repositories.subscriptions_repo import SubscriptionsRepository
from app.repositories.users_repo import UsersRepository

logger = logging.getLogger(__name__)

_IATA_RE = re.compile(r"^[A-Z]{3}$")


class SubscriptionError(Exception):
    """User-facing subscription failure (duplicate, unknown user, bad city)."""


class SubscriptionsService:
    """Business rules around subscriptions (dup checks, ownership)."""

    def __init__(
        self,
        subs_repo: SubscriptionsRepository | None = None,
        users_repo: UsersRepository | None = None,
    ) -> None:
        self._subs = subs_repo or SubscriptionsRepository()
        self._users = users_repo or UsersRepository()

    async def create(
        self,
        session: AsyncSession,
        *,
        telegram_id: int,
        origin_iata: str,
        destination_iata: str,
        program_code: str | None = None,
        max_price_rub: int | None = None,
    ) -> SubscriptionModel:
        """Create a subscription, rejecting duplicates and invalid input.

        Raises:
            ``SubscriptionError`` — unknown user, origin == destination,
            non-IATA city codes, or an identical active subscription.
        """
        origin_iata = origin_iata.strip().upper()
        destination_iata = destination_iata.strip().upper()

        if not _IATA_RE.match(origin_iata) or not _IATA_RE.match(destination_iata):
            raise SubscriptionError(
                "Коды городов должны быть трёхбуквенными IATA-кодами (например, KGD)"
            )
        if origin_iata == destination_iata:
            raise SubscriptionError("Город вылета и город прибытия совпадают")
        if max_price_rub is not None and max_price_rub <= 0:
            raise SubscriptionError("Порог цены должен быть положительным числом")

        user = await self._users.get_by_telegram_id(session, telegram_id)
        if user is None:
            raise SubscriptionError(
                "Пользователь не найден — сначала отправьте /start"
            )

        existing = await self._subs.find_identical(
            session,
            user_id=user.id,
            origin_iata=origin_iata,
            destination_iata=destination_iata,
            program_code=program_code,
        )
        if existing is not None and existing.is_active:
            raise SubscriptionError(
                "Такая подписка уже существует — /subscriptions покажет список"
            )
        if existing is not None:
            # Previously deactivated → reactivate with fresh parameters.
            existing.is_active = True
            existing.deactivated_at = None
            existing.max_price_rub = max_price_rub
            await session.flush()
            logger.info("Subscription reactivated: id=%s", existing.id)
            return existing

        subscription = await self._subs.create(
            session,
            user_id=user.id,
            origin_iata=origin_iata,
            destination_iata=destination_iata,
            program_code=program_code,
            max_price_rub=max_price_rub,
        )
        logger.info(
            "Subscription created: id=%s user=%s %s→%s",
            subscription.id,
            telegram_id,
            origin_iata,
            destination_iata,
        )
        return subscription

    async def deactivate(
        self,
        session: AsyncSession,
        *,
        telegram_id: int,
        subscription_id: int,
    ) -> bool:
        """Deactivate a subscription owned by ``telegram_id``.

        Returns False when the subscription does not exist or belongs to
        another user (ownership check prevents cross-user deletion).
        """
        user = await self._users.get_by_telegram_id(session, telegram_id)
        if user is None:
            return False
        subscription = await self._subs.get(session, subscription_id)
        if subscription is None or subscription.user_id != user.id:
            return False
        if not subscription.is_active:
            return False
        return await self._subs.deactivate(session, subscription_id)

    async def list_for_user(
        self,
        session: AsyncSession,
        telegram_id: int,
        *,
        active_only: bool = True,
    ) -> list[SubscriptionModel]:
        user = await self._users.get_by_telegram_id(session, telegram_id)
        if user is None:
            return []
        result = await self._subs.list_for_user(
            session, user_id=user.id, active_only=active_only
        )
        return list(result)

    async def user_model(
        self, session: AsyncSession, telegram_id: int
    ) -> UserModel | None:
        return await self._users.get_by_telegram_id(session, telegram_id)
