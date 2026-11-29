"""Repository for subsidized routes: upsert, diff support and search."""
from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import RouteModel
from app.models.domain import SubsidizedRoute

logger = logging.getLogger(__name__)


class UpsertStatus(StrEnum):
    """Outcome of storing one route from a parser snapshot."""

    CREATED = "created"      # route appeared for the first time
    UPDATED = "updated"      # existed, but content (price/seasons) changed
    UNCHANGED = "unchanged"  # existed with identical content


@dataclass(frozen=True, slots=True)
class UpsertOutcome:
    """Result of upserting a single route."""

    status: UpsertStatus
    route: SubsidizedRoute
    db_id: int
    old_price_rub: int | None = None  # set only for UPDATED


class RoutesRepository:
    """CRUD + snapshot-sync operations for ``routes``."""

    # ----- Mapping helpers -------------------------------------------------

    @staticmethod
    def _to_db(route: SubsidizedRoute, *, now: datetime) -> RouteModel:
        return RouteModel(
            airline_id=route.airline_id,
            program_code=route.program.value,
            origin_iata=route.origin_iata,
            origin_name=route.origin_name,
            destination_iata=route.destination_iata,
            destination_name=route.destination_name,
            max_price_rub=route.max_price_rub,
            transfer=route.transfer,
            transfer_via=list(route.transfer_via),
            season_periods=[p.model_dump(mode="json") for p in route.season_periods],
            eligibility=[e.value for e in route.eligibility],
            source_url=str(route.source_url) if route.source_url else None,
            last_seen_at=now,
            is_active=True,
        )

    @staticmethod
    def to_domain(model: RouteModel) -> SubsidizedRoute:
        from app.models.domain import EligibilityCategory, Program, SeasonPeriod

        seasons = [
            SeasonPeriod.model_validate(p)
            for p in (model.season_periods or [])
        ]
        return SubsidizedRoute(
            airline_id=model.airline_id,
            program=Program(model.program_code),
            origin_iata=model.origin_iata,
            origin_name=model.origin_name,
            destination_iata=model.destination_iata,
            destination_name=model.destination_name,
            max_price_rub=model.max_price_rub,
            transfer=model.transfer,
            transfer_via=list(model.transfer_via or []),
            season_periods=seasons,
            eligibility=[EligibilityCategory(e) for e in (model.eligibility or [])],
            source_url=model.source_url,
        )

    # ----- Core upsert -----------------------------------------------------

    async def upsert(
        self, session: AsyncSession, route: SubsidizedRoute
    ) -> UpsertOutcome:
        """Insert or update a route by its natural key.

        Content comparison covers price and mutable attributes (seasons,
        eligibility, transfer info). ``first_seen_at`` is preserved on update;
        ``last_seen_at``/``is_active`` are always refreshed.
        """
        now = datetime.now(UTC)
        stmt = select(RouteModel).where(
            RouteModel.airline_id == route.airline_id,
            RouteModel.program_code == route.program.value,
            RouteModel.origin_iata == route.origin_iata,
            RouteModel.destination_iata == route.destination_iata,
        )
        existing = await session.scalar(stmt)

        if existing is None:
            model = self._to_db(route, now=now)
            session.add(model)
            await session.flush()
            logger.debug("Route created: %s", route)
            return UpsertOutcome(UpsertStatus.CREATED, route, model.id)

        changed = (
            existing.max_price_rub != route.max_price_rub
            or existing.transfer != route.transfer
            or (existing.season_periods or [])
            != [p.model_dump(mode="json") for p in route.season_periods]
            or (existing.eligibility or [])
            != [e.value for e in route.eligibility]
            or (existing.transfer_via or []) != list(route.transfer_via)
        )
        old_price = existing.max_price_rub

        existing.max_price_rub = route.max_price_rub
        existing.origin_name = route.origin_name
        existing.destination_name = route.destination_name
        existing.transfer = route.transfer
        existing.transfer_via = list(route.transfer_via)
        existing.season_periods = [p.model_dump(mode="json") for p in route.season_periods]
        existing.eligibility = [e.value for e in route.eligibility]
        existing.source_url = str(route.source_url) if route.source_url else None
        existing.last_seen_at = now
        existing.is_active = True

        status = UpsertStatus.UPDATED if changed else UpsertStatus.UNCHANGED
        logger.debug("Route %s: %s", route, status.value)
        return UpsertOutcome(status, route, existing.id, old_price if changed else None)

    # ----- Snapshot diff support -------------------------------------------

    async def get_active_by_airline(
        self, session: AsyncSession, airline_id: str
    ) -> Sequence[RouteModel]:
        """All routes currently marked active for one airline."""
        result = await session.scalars(
            select(RouteModel).where(
                RouteModel.airline_id == airline_id,
                RouteModel.is_active.is_(True),
            )
        )
        return result.all()

    async def deactivate_missing(
        self,
        session: AsyncSession,
        airline_id: str,
        keep_db_ids: set[int],
    ) -> list[RouteModel]:
        """Deactivate active routes of ``airline_id`` absent from ``keep_db_ids``.

        Returns the deactivated models so the service layer can notify
        subscribers about disappeared routes. Routes are never hard-deleted.
        """
        active = await self.get_active_by_airline(session, airline_id)
        disappeared = [m for m in active if m.id not in keep_db_ids]
        for model in disappeared:
            model.is_active = False
            model.last_seen_at = datetime.now(UTC)
        if disappeared:
            await session.flush()
        return disappeared

    # ----- Search / lookup -------------------------------------------------

    async def get(self, session: AsyncSession, route_id: int) -> RouteModel | None:
        return await session.get(RouteModel, route_id)

    async def search(
        self,
        session: AsyncSession,
        *,
        origin_iata: str | None = None,
        destination_iata: str | None = None,
        program_code: str | None = None,
        airline_id: str | None = None,
        max_price_rub: int | None = None,
        active_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[Sequence[RouteModel], int]:
        """Filtered search returning ``(items, total)`` for pagination."""
        conditions = []
        if active_only:
            conditions.append(RouteModel.is_active.is_(True))
        if origin_iata:
            conditions.append(RouteModel.origin_iata == origin_iata.upper())
        if destination_iata:
            conditions.append(RouteModel.destination_iata == destination_iata.upper())
        if program_code:
            conditions.append(RouteModel.program_code == program_code)
        if airline_id:
            conditions.append(RouteModel.airline_id == airline_id)
        if max_price_rub is not None:
            conditions.append(RouteModel.max_price_rub <= max_price_rub)

        where = (*conditions,) if conditions else (True,)
        total = await session.scalar(
            select(func.count()).select_from(RouteModel).where(*where)
        )
        result = await session.scalars(
            select(RouteModel)
            .where(*where)
            # Priced routes first; routes without a published price (S7)
            # sort last, after the priced ones.
            .order_by(RouteModel.max_price_rub.is_(None), RouteModel.max_price_rub, RouteModel.id)
            .limit(limit)
            .offset(offset)
        )
        return result.all(), int(total or 0)

    async def count_active(self, session: AsyncSession) -> int:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(RouteModel)
                .where(RouteModel.is_active.is_(True))
            )
            or 0
        )

    async def recent(
        self, session: AsyncSession, *, limit: int = 15
    ) -> Sequence[RouteModel]:
        """Newest active routes by ``first_seen_at`` — the «born now» feed.

        Each parse cycle stamps ``first_seen_at`` when a route is discovered
        for the first time; this query surfaces those freshest finds.
        """
        result = await session.scalars(
            select(RouteModel)
            .where(RouteModel.is_active.is_(True))
            .order_by(RouteModel.first_seen_at.desc(), RouteModel.id.desc())
            .limit(limit)
        )
        return result.all()
