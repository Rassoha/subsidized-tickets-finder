"""RouteService: turns parser snapshots into DB state and diff reports.

The core of the parse cycle:

  1. Ensure reference rows exist (programs, airline directory).
  2. Upsert every route from the parser's ``ParseResult`` by its natural key
     (airline, program, origin, destination) — new routes are created,
     changed routes update price/seasons/eligibility.
  3. Deactivate routes of the airline that vanished from the snapshot.

The returned :class:`SyncReport` is what the notification matcher consumes:
it knows which routes are new, which changed price, and which disappeared.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.domain import ParseResult, SubsidizedRoute
from app.repositories.reference_repo import ReferenceRepository
from app.repositories.routes_repo import RoutesRepository, UpsertOutcome, UpsertStatus

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PriceChange:
    """A route whose maximum tariff changed between snapshots."""

    route: SubsidizedRoute
    db_id: int
    old_price_rub: int
    new_price_rub: int | None


@dataclass(slots=True)
class SyncReport:
    """Outcome of syncing one airline's parse result into the DB."""

    airline_id: str
    fetched_at: datetime
    created: list[tuple[SubsidizedRoute, int]] = field(default_factory=list)
    price_changes: list[PriceChange] = field(default_factory=list)
    unchanged_count: int = 0
    disappeared: list[tuple[SubsidizedRoute, int]] = field(default_factory=list)
    total_in_snapshot: int = 0

    @property
    def has_changes(self) -> bool:
        return bool(self.created or self.price_changes or self.disappeared)


class RoutesService:
    """Persistence of parse snapshots + diff computation."""

    def __init__(
        self,
        routes_repo: RoutesRepository | None = None,
        reference_repo: ReferenceRepository | None = None,
    ) -> None:
        self._routes = routes_repo or RoutesRepository()
        self._reference = reference_repo or ReferenceRepository()

    async def sync_result(
        self, session: AsyncSession, result: ParseResult
    ) -> SyncReport:
        """Apply a parser result to the DB and return the diff report."""
        await self._reference.ensure_programs(session)
        await self._ensure_airline(session, result.airline_id)

        created: list[tuple[SubsidizedRoute, int]] = []
        price_changes: list[PriceChange] = []
        unchanged = 0
        seen_ids: set[int] = set()

        for route in result.routes:
            outcome: UpsertOutcome = await self._routes.upsert(session, route)
            seen_ids.add(outcome.db_id)
            if outcome.status is UpsertStatus.CREATED:
                created.append((route, outcome.db_id))
            elif (
                outcome.status is UpsertStatus.UPDATED
                and outcome.old_price_rub is not None
                and outcome.old_price_rub != route.max_price_rub
            ):
                # Content changed AND the tariff actually moved — eligibility
                # tweaks alone are not a price change worth notifying about.
                price_changes.append(
                    PriceChange(
                        route=route,
                        db_id=outcome.db_id,
                        old_price_rub=outcome.old_price_rub,
                        new_price_rub=route.max_price_rub,
                    )
                )
            else:
                unchanged += 1

        disappeared_models = await self._routes.deactivate_missing(
            session, result.airline_id, keep_db_ids=seen_ids
        )
        disappeared = [(self._routes.to_domain(m), m.id) for m in disappeared_models]

        report = SyncReport(
            airline_id=result.airline_id,
            fetched_at=result.fetched_at,
            created=created,
            price_changes=price_changes,
            unchanged_count=unchanged,
            disappeared=disappeared,
            total_in_snapshot=result.route_count,
        )
        logger.info(
            "Sync %s: %d created, %d price changes, %d unchanged, %d disappeared",
            result.airline_id,
            len(created),
            len(price_changes),
            unchanged,
            len(disappeared),
        )
        return report

    async def _ensure_airline(self, session: AsyncSession, airline_id: str) -> None:
        """Make sure the airline directory row exists (FK target for routes)."""
        from app.parsers.registry import get_parser

        info = get_parser(airline_id).airline_info()
        await self._reference.ensure_airline(session, info)

    # ----- Read helpers for the API layer ----------------------------------

    async def search(
        self, session: AsyncSession, **filters
    ) -> tuple[list[SubsidizedRoute], int]:
        models, total = await self._routes.search(session, **filters)
        return [self._routes.to_domain(m) for m in models], total

    async def get_route(
        self, session: AsyncSession, route_id: int
    ) -> SubsidizedRoute | None:
        model = await self._routes.get(session, route_id)
        return self._routes.to_domain(model) if model else None

    async def recent(
        self, session: AsyncSession, *, limit: int = 15
    ) -> list[tuple[SubsidizedRoute, datetime]]:
        """Freshest finds: active routes ordered by discovery time (newest first).

        Returns ``(route, first_seen_at)`` pairs — the «born now» feed behind
        the bot's ``/fresh`` command.
        """
        models = await self._routes.recent(session, limit=limit)
        return [(self._routes.to_domain(m), m.first_seen_at) for m in models]
