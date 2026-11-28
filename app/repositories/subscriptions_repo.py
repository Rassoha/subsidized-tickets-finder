"""Repository for user subscriptions."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import SubscriptionModel, UserModel


class SubscriptionsRepository:
    """CRUD + matching lookups for ``subscriptions``."""

    async def create(
        self,
        session: AsyncSession,
        *,
        user_id: int,
        origin_iata: str,
        destination_iata: str,
        program_code: str | None = None,
        max_price_rub: int | None = None,
    ) -> SubscriptionModel:
        model = SubscriptionModel(
            user_id=user_id,
            origin_iata=origin_iata.upper(),
            destination_iata=destination_iata.upper(),
            program_code=program_code,
            max_price_rub=max_price_rub,
        )
        session.add(model)
        await session.flush()
        return model

    async def get(
        self, session: AsyncSession, subscription_id: int
    ) -> SubscriptionModel | None:
        return await session.get(SubscriptionModel, subscription_id)

    async def find_identical(
        self,
        session: AsyncSession,
        *,
        user_id: int,
        origin_iata: str,
        destination_iata: str,
        program_code: str | None,
    ) -> SubscriptionModel | None:
        """Exact-match lookup including NULL program handling.

        The DB unique constraint treats two NULLs as distinct rows, so the
        service layer uses this explicit check to reject duplicates.
        """
        stmt = select(SubscriptionModel).where(
            SubscriptionModel.user_id == user_id,
            SubscriptionModel.origin_iata == origin_iata.upper(),
            SubscriptionModel.destination_iata == destination_iata.upper(),
        )
        if program_code is None:
            stmt = stmt.where(SubscriptionModel.program_code.is_(None))
        else:
            stmt = stmt.where(SubscriptionModel.program_code == program_code)
        return await session.scalar(stmt)

    async def list_for_user(
        self,
        session: AsyncSession,
        *,
        user_id: int,
        active_only: bool = True,
    ) -> Sequence[SubscriptionModel]:
        stmt = select(SubscriptionModel).where(SubscriptionModel.user_id == user_id)
        if active_only:
            stmt = stmt.where(SubscriptionModel.is_active.is_(True))
        stmt = stmt.order_by(SubscriptionModel.created_at.desc(), SubscriptionModel.id)
        result = await session.scalars(stmt)
        return result.all()

    async def find_matching(
        self,
        session: AsyncSession,
        *,
        origin_iata: str,
        destination_iata: str,
        program_code: str | None = None,
    ) -> Sequence[SubscriptionModel]:
        """Active subscriptions matching a route direction.

        A subscription with ``program_code = NULL`` matches any program;
        otherwise programs must be equal. Used by the notification matcher for
        newly parsed routes.
        """
        stmt = select(SubscriptionModel).where(
            SubscriptionModel.is_active.is_(True),
            SubscriptionModel.origin_iata == origin_iata.upper(),
            SubscriptionModel.destination_iata == destination_iata.upper(),
        )
        if program_code is None:
            stmt = stmt.where(SubscriptionModel.program_code.is_(None))
        else:
            # SQL "IN (x, NULL)" never matches NULL values, so express
            # "this program or any program" explicitly with OR.
            stmt = stmt.where(
                or_(
                    SubscriptionModel.program_code == program_code,
                    SubscriptionModel.program_code.is_(None),
                )
            )
        result = await session.scalars(stmt)
        return result.all()

    async def deactivate(
        self, session: AsyncSession, subscription_id: int
    ) -> bool:
        """Soft-deactivate a subscription. Returns False if it does not exist."""
        model = await session.get(SubscriptionModel, subscription_id)
        if model is None:
            return False
        model.is_active = False
        model.deactivated_at = datetime.now(timezone.utc)
        await session.flush()
        return True

    async def count_active(self, session: AsyncSession) -> int:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(SubscriptionModel)
                .where(SubscriptionModel.is_active.is_(True))
            )
            or 0
        )

    async def get_user_model(
        self, session: AsyncSession, user_id: int
    ) -> UserModel | None:
        return await session.get(UserModel, user_id)
