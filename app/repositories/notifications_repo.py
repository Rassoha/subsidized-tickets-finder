"""Repository for the deduplicated notification journal."""
from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import NotificationLogModel

logger = logging.getLogger(__name__)


class NotificationsRepository:
    """Insert-only journal with UNIQUE(dedup_key) as the dedup mechanism."""

    async def try_log(
        self,
        session: AsyncSession,
        *,
        subscription_id: int,
        route_id: int,
        dedup_key: str,
    ) -> bool:
        """Reserve the dedup slot atomically.

        Returns ``True`` if this (subscription, route, key) combination was
        never seen before and the caller should send the notification;
        ``False`` if it is a duplicate. The UNIQUE insert is atomic even with
        concurrent workers, unlike a check-then-insert.

        The journal row is committed together with the rest of the parse
        transaction; if sending later fails, the caller updates ``status``
        via :meth:`mark_failed`.
        """
        # Both dialects support ON CONFLICT DO NOTHING; pick the right one
        # from the session's bind (postgresql in production, sqlite in tests).
        insert = (
            pg_insert
            if session.bind.dialect.name == "postgresql"
            else sqlite_insert
        )
        stmt = (
            insert(NotificationLogModel)
            .values(
                subscription_id=subscription_id,
                route_id=route_id,
                dedup_key=dedup_key,
                status="pending",
            )
            .on_conflict_do_nothing(index_elements=["dedup_key"])
        )
        try:
            result = await session.execute(stmt)
            return bool(result.rowcount)
        except IntegrityError:
            # SQLite race path / deferrable constraint edge case: treat as dup.
            await session.rollback()
            logger.debug("Dedup key already present: %s", dedup_key)
            return False

    async def mark_status(
        self,
        session: AsyncSession,
        *,
        dedup_key: str,
        status: str,
        error_detail: str | None = None,
    ) -> bool:
        """Update the journal row status after the send attempt."""
        stmt = select(NotificationLogModel).where(
            NotificationLogModel.dedup_key == dedup_key
        )
        model = await session.scalar(stmt)
        if model is None:
            return False
        model.status = status
        model.error_detail = error_detail
        await session.flush()
        return True

    async def count_by_status(self, session: AsyncSession, status: str) -> int:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(NotificationLogModel)
                .where(NotificationLogModel.status == status)
            )
            or 0
        )

    async def count(self, session: AsyncSession) -> int:
        return int(
            await session.scalar(
                select(func.count()).select_from(NotificationLogModel)
            )
            or 0
        )
