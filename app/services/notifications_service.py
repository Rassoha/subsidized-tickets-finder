"""NotificationsService: match route changes to subscriptions and dispatch.

Pipeline (one parse cycle):

  1. ``collect_from_sync`` — walk a :class:`~app.services.routes_service.SyncReport`,
     find active subscriptions matching each changed route (direction +
     program + price threshold) and build pending notifications with
     dedup keys.
  2. ``dispatch`` — atomically reserve a dedup slot in ``notifications_log``
     (UNIQUE insert) and deliver through the injected ``sender`` (the bot).
     Delivery result is written back to the journal row.

Dedup key shape: ``<subscription_id>:<route_db_id>:<price|noprice|gone>:<YYYY-MM>``
— the same route with the same price notifies a subscriber at most once a
month, while a price change produces a new key (and thus a new notification).
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import SubscriptionModel
from app.models.domain import SubsidizedRoute
from app.repositories.notifications_repo import NotificationsRepository
from app.repositories.reference_repo import PROGRAM_CATALOG, ReferenceRepository
from app.repositories.routes_repo import RoutesRepository
from app.repositories.subscriptions_repo import SubscriptionsRepository
from app.repositories.users_repo import UsersRepository
from app.services.routes_service import PriceChange, SyncReport

logger = logging.getLogger(__name__)

Sender = Callable[[int, str], Awaitable[bool]]

#: Human-readable eligibility labels for notification texts.
_ELIGIBILITY_LABELS: dict[str, str] = {
    "youth_under_23": "молодёжь до 23 лет",
    "female_55_plus": "женщины 55+",
    "male_60_plus": "мужчины 60+",
    "disabled_group_1": "инвалиды I группы",
    "disabled_children": "дети-инвалиды",
    "disabled_from_childhood_2_3": "инвалиды с детства II/III группы",
    "large_family": "многодетные семьи",
    "military_cadet": "курсанты военных вузов",
    "dfo_residents": "жители ДФО",
    "svo_veterans_dfo": "ветераны СВО из ДФО",
    "kaliningrad_residents": "жители Калининградской области",
    "kaliningrad_students": "студенты вузов Калининградской области",
    "arctic_residents": "жители Арктической зоны",
    "ocean_camp_voucher": "путёвки в ВДЦ «Океан»",
    "all_rf_citizens": "все граждане РФ",
}


@dataclass(slots=True)
class PendingNotification:
    """One subscription × route change awaiting delivery."""

    telegram_id: int
    subscription_id: int
    route_db_id: int
    dedup_key: str
    kind: str  # "new" | "price_change" | "disappeared"
    text: str


@dataclass(slots=True)
class DispatchStats:
    sent: int = 0
    failed: int = 0
    dedup_skipped: int = 0


class NotificationsService:
    """Matcher + dispatcher for route-change notifications."""

    def __init__(
        self,
        subs_repo: SubscriptionsRepository | None = None,
        users_repo: UsersRepository | None = None,
        routes_repo: RoutesRepository | None = None,
        notifications_repo: NotificationsRepository | None = None,
        reference_repo: ReferenceRepository | None = None,
    ) -> None:
        self._subs = subs_repo or SubscriptionsRepository()
        self._users = users_repo or UsersRepository()
        self._routes = routes_repo or RoutesRepository()
        self._journal = notifications_repo or NotificationsRepository()
        self._reference = reference_repo or ReferenceRepository()

    # ----- Matching ---------------------------------------------------------

    async def collect_from_sync(
        self, session: AsyncSession, report: SyncReport
    ) -> list[PendingNotification]:
        """Build pending notifications from a route sync report."""
        airline = await self._reference.get_airline(session, report.airline_id)
        airline_name = airline.name if airline else report.airline_id

        pending: list[PendingNotification] = []

        for route, db_id in report.created:
            pending.extend(
                await self._collect_for_route(
                    session, route, db_id, kind="new", airline_name=airline_name
                )
            )
        for change in report.price_changes:
            pending.extend(
                await self._collect_price_change(
                    session, change, airline_name=airline_name
                )
            )
        for route, db_id in report.disappeared:
            pending.extend(
                await self._collect_for_route(
                    session, route, db_id, kind="disappeared", airline_name=airline_name
                )
            )

        logger.info(
            "Matched %d pending notifications for %s", len(pending), report.airline_id
        )
        return pending

    async def _collect_for_route(
        self,
        session: AsyncSession,
        route: SubsidizedRoute,
        db_id: int,
        *,
        kind: str,
        airline_name: str,
    ) -> list[PendingNotification]:
        matches = await self._subs.find_matching(
            session,
            origin_iata=route.origin_iata,
            destination_iata=route.destination_iata,
            program_code=route.program.value,
        )
        pending: list[PendingNotification] = []
        now = datetime.now(timezone.utc)
        for sub in matches:
            if not self._price_matches(sub, route) and kind == "new":
                continue
            user = await self._users.get_by_id(session, sub.user_id)
            if user is None or user.is_blocked:
                continue
            if kind == "disappeared":
                price_part = "gone"
            else:
                price_part = str(route.max_price_rub) if route.max_price_rub else "noprice"
            dedup_key = f"{sub.id}:{db_id}:{price_part}:{now:%Y-%m}"
            pending.append(
                PendingNotification(
                    telegram_id=user.telegram_id,
                    subscription_id=sub.id,
                    route_db_id=db_id,
                    dedup_key=dedup_key,
                    kind=kind,
                    text=self.format_message(route, kind, airline_name, sub),
                )
            )
        return pending

    async def _collect_price_change(
        self,
        session: AsyncSession,
        change: PriceChange,
        *,
        airline_name: str,
    ) -> list[PendingNotification]:
        matches = await self._subs.find_matching(
            session,
            origin_iata=change.route.origin_iata,
            destination_iata=change.route.destination_iata,
            program_code=change.route.program.value,
        )
        pending: list[PendingNotification] = []
        now = datetime.now(timezone.utc)
        for sub in matches:
            # Only subscribers whose threshold still admits the new price.
            if change.new_price_rub is not None and sub.max_price_rub is not None:
                if change.new_price_rub > sub.max_price_rub:
                    continue
            user = await self._users.get_by_id(session, sub.user_id)
            if user is None or user.is_blocked:
                continue
            new_price_part = (
                str(change.new_price_rub) if change.new_price_rub else "noprice"
            )
            dedup_key = f"{sub.id}:{change.db_id}:{new_price_part}:{now:%Y-%m}"
            pending.append(
                PendingNotification(
                    telegram_id=user.telegram_id,
                    subscription_id=sub.id,
                    route_db_id=change.db_id,
                    dedup_key=dedup_key,
                    kind="price_change",
                    text=self.format_price_change(change, airline_name, sub),
                )
            )
        return pending

    @staticmethod
    def _price_matches(sub: SubscriptionModel, route: SubsidizedRoute) -> bool:
        """Subscription price threshold vs the route's max price.

        A route without a published price always matches (inform > skip).
        """
        if sub.max_price_rub is None or route.max_price_rub is None:
            return True
        return route.max_price_rub <= sub.max_price_rub

    # ----- Dispatch ---------------------------------------------------------

    async def dispatch(
        self,
        session: AsyncSession,
        pending: list[PendingNotification],
        sender: Sender,
    ) -> DispatchStats:
        """Deliver pending notifications, journaling each attempt atomically."""
        stats = DispatchStats()
        for item in pending:
            reserved = await self._journal.try_log(
                session,
                subscription_id=item.subscription_id,
                route_id=item.route_db_id,
                dedup_key=item.dedup_key,
            )
            if not reserved:
                stats.dedup_skipped += 1
                continue
            try:
                delivered = await sender(item.telegram_id, item.text)
            except Exception as exc:  # noqa: BLE001 — sender errors never abort the batch
                logger.warning(
                    "Sender raised for telegram_id=%s: %s", item.telegram_id, exc
                )
                delivered = False
            status = "sent" if delivered else "failed"
            await self._journal.mark_status(
                session, dedup_key=item.dedup_key, status=status
            )
            if delivered:
                stats.sent += 1
            else:
                stats.failed += 1
        logger.info(
            "Dispatch done: %d sent, %d failed, %d dedup skipped",
            stats.sent,
            stats.failed,
            stats.dedup_skipped,
        )
        return stats

    # ----- Formatting -------------------------------------------------------

    @staticmethod
    def _fmt_price(price: int | None) -> str:
        """Price with thin thousands separators: 10200 → «10 200»."""
        if price is None:
            return "не опубликована"
        return f"{price:,}".replace(",", " ")

    def format_message(
        self,
        route: SubsidizedRoute,
        kind: str,
        airline_name: str,
        sub: SubscriptionModel,
    ) -> str:
        header = (
            "🛫 Новый субсидированный маршрут!"
            if kind == "new"
            else "⚠️ Маршрут исчез из субсидированной программы"
        )
        price = (
            f"💰 Цена: до {self._fmt_price(route.max_price_rub)} ₽"
            if route.max_price_rub
            else "💰 Цена: не опубликована перевозчиком"
        )
        if route.season_periods:
            seasons = "; ".join(
                f"{p.start:%d.%m}–{p.end:%d.%m}" for p in route.season_periods
            )
        else:
            seasons = "круглый год"
        program_title = PROGRAM_CATALOG.get(route.program.value, ("?",))[0]
        categories = (
            ", ".join(_ELIGIBILITY_LABELS.get(e.value, e.value) for e in route.eligibility)
            or "уточните на сайте перевозчика"
        )
        transfer = (
            f" (трансфер: {', '.join(route.transfer_via)})" if route.transfer else ""
        )
        return (
            f"{header}\n"
            f"✈️ {airline_name}: {route.origin_name} → {route.destination_name}"
            f"{transfer}\n"
            f"{price}\n"
            f"🗓 Период: {seasons}\n"
            f"🏛 Программа: {program_title}\n"
            f"👥 Категории: {categories}\n"
            f"🔍 Ваша подписка: {sub.origin_iata} → {sub.destination_iata}"
        )

    def format_price_change(
        self,
        change: PriceChange,
        airline_name: str,
        sub: SubscriptionModel,
    ) -> str:
        route = change.route
        cheaper = (change.new_price_rub or 0) < change.old_price_rub
        arrow = "📉" if cheaper else "📈"
        direction = "снизилась" if cheaper else "выросла"
        return (
            f"{arrow} Цена на субсидированный маршрут {direction}!\n"
            f"✈️ {airline_name}: {route.origin_name} → {route.destination_name}\n"
            f"💰 Была: {self._fmt_price(change.old_price_rub)} ₽ → "
            f"Стала: {self._fmt_price(change.new_price_rub)} ₽\n"
            f"🔍 Ваша подписка: {sub.origin_iata} → {sub.destination_iata}"
        )
