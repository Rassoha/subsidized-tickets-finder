"""Unit tests for repositories on in-memory SQLite."""
from __future__ import annotations

from datetime import UTC, date

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.domain import EligibilityCategory, Program, SeasonPeriod
from app.repositories.notifications_repo import NotificationsRepository
from app.repositories.routes_repo import RoutesRepository, UpsertStatus
from app.repositories.subscriptions_repo import SubscriptionsRepository
from app.repositories.users_repo import UsersRepository


class TestRoutesRepository:
    async def test_upsert_creates_new_route(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        outcome = await repo.upsert(
            seeded_session, make_route(origin_iata="LED", destination_iata="OVB")
        )
        assert outcome.status is UpsertStatus.CREATED
        assert outcome.db_id > 0

    async def test_upsert_same_route_twice_is_unchanged(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        route = make_route()
        first = await repo.upsert(seeded_session, route)
        second = await repo.upsert(seeded_session, route)
        assert first.status is UpsertStatus.UNCHANGED  # seeded row, same content
        assert second.status is UpsertStatus.UNCHANGED
        assert first.db_id == second.db_id

    async def test_upsert_price_change_detected(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        cheaper = make_route(max_price_rub=8500)
        outcome = await repo.upsert(seeded_session, cheaper)
        assert outcome.status is UpsertStatus.UPDATED
        assert outcome.old_price_rub == 9000
        assert outcome.db_id == 1  # same natural key → same row updated

    async def test_upsert_refreshes_active_flag(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        route = await repo.upsert(seeded_session, make_route(max_price_rub=8000))
        rows = await repo.get_active_by_airline(seeded_session, "nordwind")
        assert any(m.id == route.db_id for m in rows)

    async def test_deactivate_missing_marks_absent_routes(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        # seeded route id=1 (KZN-VOG). Add a second route.
        extra = await repo.upsert(
            seeded_session, make_route(origin_iata="LED", destination_iata="KZN")
        )
        disappeared = await repo.deactivate_missing(
            seeded_session, "nordwind", keep_db_ids={extra.db_id}
        )
        assert [m.id for m in disappeared] == [1]

        items, total = await repo.search(seeded_session, airline_id="nordwind")
        assert total == 1  # only the kept route is active
        assert items[0].id == extra.db_id

    async def test_search_filters(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        await repo.upsert(
            seeded_session,
            make_route(origin_iata="LED", destination_iata="OVB", max_price_rub=5000),
        )

        items, total = await repo.search(
            seeded_session, origin_iata="led", destination_iata="OVB"
        )
        assert total == 1
        assert items[0].origin_iata == "LED"

        items, total = await repo.search(seeded_session, max_price_rub=5000)
        assert total == 1
        assert items[0].max_price_rub == 5000

        _, total = await repo.search(seeded_session, max_price_rub=1000)
        assert total == 0

    async def test_search_pagination(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        for dest in ("OVB", "LED", "AER"):
            await repo.upsert(
                seeded_session, make_route(origin_iata="KZN", destination_iata=dest)
            )
        # seeded route (KZN-VOG) + 3 created above
        items, total = await repo.search(seeded_session, limit=2, offset=0)
        assert total == 4
        assert len(items) == 2
        items, _ = await repo.search(seeded_session, limit=2, offset=2)
        assert len(items) == 2
        items, _ = await repo.search(seeded_session, limit=2, offset=4)
        assert len(items) == 0

    async def test_to_domain_roundtrip(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        route = make_route(
            max_price_rub=7777,
            season_periods=[SeasonPeriod(start=date(2026, 1, 1), end=date(2026, 4, 30))],
            eligibility=[EligibilityCategory.ALL_RF_CITIZENS],
            transfer=True,
            transfer_via=["MOW"],
        )
        outcome = await repo.upsert(seeded_session, route)
        model = await repo.get(seeded_session, outcome.db_id)
        restored = repo.to_domain(model)
        assert restored.max_price_rub == 7777
        assert restored.program is Program.REGIONAL
        assert restored.origin_iata == "KZN"
        assert restored.season_periods[0].start == date(2026, 1, 1)
        assert restored.eligibility == [EligibilityCategory.ALL_RF_CITIZENS]
        assert restored.transfer is True
        assert restored.transfer_via == ["MOW"]


class TestUsersRepository:
    async def test_get_or_create_then_update(
        self, db_session: AsyncSession
    ) -> None:
        repo = UsersRepository()
        user = await repo.get_or_create(
            db_session, 42, username="ivan", first_name="Иван"
        )
        assert user.id > 0

        again = await repo.get_or_create(
            db_session, 42, username="ivan_new", first_name="Иван"
        )
        assert again.id == user.id
        assert again.username == "ivan_new"

    async def test_set_blocked(self, db_session: AsyncSession) -> None:
        repo = UsersRepository()
        await repo.get_or_create(db_session, 42)
        assert await repo.set_blocked(db_session, 42, True) is True
        user = await repo.get_by_telegram_id(db_session, 42)
        assert user.is_blocked is True
        assert await repo.set_blocked(db_session, 999, True) is False


class TestSubscriptionsRepository:
    async def test_create_and_find_identical(
        self, seeded_session: AsyncSession
    ) -> None:
        users = UsersRepository()
        subs = SubscriptionsRepository()
        user = await users.get_or_create(seeded_session, 42)

        created = await subs.create(
            seeded_session,
            user_id=user.id,
            origin_iata="kzn",
            destination_iata="VOG",
            program_code=None,
            max_price_rub=8000,
        )
        assert created.origin_iata == "KZN"  # normalized to upper case

        found = await subs.find_identical(
            seeded_session,
            user_id=user.id,
            origin_iata="KZN",
            destination_iata="VOG",
            program_code=None,
        )
        assert found.id == created.id
        assert found.max_price_rub == 8000

    async def test_find_identical_distinguishes_null_program(
        self, seeded_session: AsyncSession
    ) -> None:
        users = UsersRepository()
        subs = SubscriptionsRepository()
        user = await users.get_or_create(seeded_session, 42)
        await subs.create(
            seeded_session,
            user_id=user.id,
            origin_iata="KZN",
            destination_iata="VOG",
            program_code=None,
        )
        found_with_program = await subs.find_identical(
            seeded_session,
            user_id=user.id,
            origin_iata="KZN",
            destination_iata="VOG",
            program_code="regional",
        )
        assert found_with_program is None

    async def test_find_matching_includes_any_program(
        self, seeded_session: AsyncSession
    ) -> None:
        users = UsersRepository()
        subs = SubscriptionsRepository()
        user = await users.get_or_create(seeded_session, 42)
        await subs.create(
            seeded_session,
            user_id=user.id,
            origin_iata="KZN",
            destination_iata="VOG",
            program_code=None,
        )
        await subs.create(
            seeded_session,
            user_id=user.id,
            origin_iata="KZN",
            destination_iata="VOG",
            program_code="kaliningrad",
        )

        matches = await subs.find_matching(
            seeded_session,
            origin_iata="KZN",
            destination_iata="VOG",
            program_code="kaliningrad",
        )
        assert len(matches) == 2  # "any program" subscription + explicit program

        matches = await subs.find_matching(
            seeded_session,
            origin_iata="KZN",
            destination_iata="VOG",
            program_code="regional",
        )
        assert len(matches) == 1
        assert matches[0].program_code is None

    async def test_list_for_user_active_only(
        self, seeded_session: AsyncSession
    ) -> None:
        users = UsersRepository()
        subs = SubscriptionsRepository()
        user = await users.get_or_create(seeded_session, 42)
        sub = await subs.create(
            seeded_session,
            user_id=user.id,
            origin_iata="KZN",
            destination_iata="VOG",
        )
        await subs.deactivate(seeded_session, sub.id)

        active = await subs.list_for_user(seeded_session, user_id=user.id)
        assert active == []
        everything = await subs.list_for_user(
            seeded_session, user_id=user.id, active_only=False
        )
        assert len(everything) == 1
        assert everything[0].is_active is False
        assert everything[0].deactivated_at is not None


class TestNotificationsRepository:
    async def _seed_subscription(self, session: AsyncSession) -> int:
        """Create user + subscription tied to the seeded route (route id=1)."""
        users = UsersRepository()
        subs = SubscriptionsRepository()
        user = await users.get_or_create(session, 42)
        sub = await subs.create(
            session,
            user_id=user.id,
            origin_iata="KZN",
            destination_iata="VOG",
        )
        return sub.id

    async def test_try_log_dedups(
        self, seeded_session: AsyncSession
    ) -> None:
        subscription_id = await self._seed_subscription(seeded_session)
        repo = NotificationsRepository()
        assert (
            await repo.try_log(
                seeded_session,
                subscription_id=subscription_id,
                route_id=1,
                dedup_key="1:9000:2026-11",
            )
            is True
        )
        assert (
            await repo.try_log(
                seeded_session,
                subscription_id=subscription_id,
                route_id=1,
                dedup_key="1:9000:2026-11",
            )
            is False
        )
        # Different key (new month) → allowed.
        assert (
            await repo.try_log(
                seeded_session,
                subscription_id=subscription_id,
                route_id=1,
                dedup_key="1:9000:2026-12",
            )
            is True
        )

    async def test_mark_status(self, seeded_session: AsyncSession) -> None:
        subscription_id = await self._seed_subscription(seeded_session)
        repo = NotificationsRepository()
        await repo.try_log(
            seeded_session,
            subscription_id=subscription_id,
            route_id=1,
            dedup_key="k1",
        )
        assert (
            await repo.mark_status(seeded_session, dedup_key="k1", status="sent")
            is True
        )
        assert await repo.count_by_status(seeded_session, "sent") == 1
        assert (
            await repo.mark_status(seeded_session, dedup_key="missing", status="sent")
            is False
        )

class TestRecentRoutes:
    async def test_recent_orders_by_first_seen_desc(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        """The /fresh feed: newest discoveries first."""
        from datetime import datetime

        from app.models.db import RouteModel

        repo = RoutesRepository()
        older = await repo.upsert(
            seeded_session, make_route(origin_iata="AAA", destination_iata="MOW")
        )
        newer = await repo.upsert(
            seeded_session, make_route(origin_iata="BBB", destination_iata="MOW")
        )
        await seeded_session.flush()

        # The upsert stamps last_seen_at, not first_seen_at (kept from insert);
        # set them explicitly to control the ordering.
        for model, ts in (
            (older.db_id, datetime(2026, 1, 1, tzinfo=UTC)),
            (1, datetime(2026, 6, 1, tzinfo=UTC)),
            (newer.db_id, datetime(2026, 12, 1, tzinfo=UTC)),
        ):
            row = await seeded_session.get(RouteModel, model if model != 1 else 1)
            row.first_seen_at = ts
        await seeded_session.flush()

        recent = await repo.recent(seeded_session, limit=3)
        assert [m.id for m in recent] == [newer.db_id, 1, older.db_id]

    async def test_recent_respects_limit(
        self, seeded_session: AsyncSession, make_route
    ) -> None:
        repo = RoutesRepository()
        for dest in ("OVB", "LED", "AER"):
            await repo.upsert(
                seeded_session,
                make_route(origin_iata="KZN", destination_iata=dest),
            )
        recent = await repo.recent(seeded_session, limit=2)
        assert len(recent) == 2
