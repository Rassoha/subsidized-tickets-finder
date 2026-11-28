"""Unit tests for the service layer (routes / subscriptions / users /
notifications) on the in-memory SQLite session.

The services run against real repositories over the seeded database — the
unit boundary here is «service + DB logic», with only the Telegram sender
faked.
"""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.models.db import NotificationLogModel
from app.models.domain import (
    EligibilityCategory,
    ParseResult,
    Program,
    SubsidizedRoute,
)
from app.services import (
    DispatchStats,
    NotificationsService,
    RoutesService,
    SubscriptionError,
    SubscriptionsService,
    UserService,
)


def _parse_result(routes: list[SubsidizedRoute], airline_id: str = "nordwind") -> ParseResult:
    return ParseResult(
        airline_id=airline_id,
        fetched_at=datetime.now(UTC),
        routes=routes,
        parser_version="0.1.0",
        source_url="https://example.com/subsidies",
    )


@pytest.fixture
def routes_service() -> RoutesService:
    return RoutesService()


@pytest.fixture
def users_service() -> UserService:
    return UserService()


@pytest.fixture
def subs_service() -> SubscriptionsService:
    return SubscriptionsService()


@pytest.fixture
def notifications_service() -> NotificationsService:
    return NotificationsService()


@pytest.fixture
async def registered_user(db_session, users_service):
    """A registered Telegram user with id 42."""
    return await users_service.register(
        db_session, 42, username="ivan", first_name="Иван"
    )


@pytest.fixture
async def user_with_subscription(seeded_session, users_service, subs_service):
    """Seeded session + registered user + active KZN→VOG subscription."""
    user = await users_service.register(seeded_session, 42, username="ivan")
    sub = await subs_service.create(
        seeded_session,
        telegram_id=42,
        origin_iata="KZN",
        destination_iata="VOG",
    )
    return seeded_session, user, sub


class TestUserService:
    async def test_register_is_idempotent(
        self, db_session, users_service
    ) -> None:
        first = await users_service.register(db_session, 42, username="a")
        second = await users_service.register(db_session, 42, username="b")
        assert first.id == second.id
        assert second.username == "b"


class TestSubscriptionsService:
    async def test_create_subscription(self, user_with_subscription) -> None:
        _session, _user, sub = user_with_subscription
        assert sub.is_active is True
        assert sub.origin_iata == "KZN"

    async def test_duplicate_subscription_raises(
        self, user_with_subscription, subs_service
    ) -> None:
        session, _user, _sub = user_with_subscription
        with pytest.raises(SubscriptionError, match="уже существует"):
            await subs_service.create(
                session,
                telegram_id=42,
                origin_iata="KZN",
                destination_iata="VOG",
            )

    async def test_reactivates_deactivated_subscription(
        self, user_with_subscription, subs_service
    ) -> None:
        session, _user, sub = user_with_subscription
        await subs_service.deactivate(
            session, telegram_id=42, subscription_id=sub.id
        )
        reactivated = await subs_service.create(
            session,
            telegram_id=42,
            origin_iata="KZN",
            destination_iata="VOG",
            max_price_rub=5000,
        )
        assert reactivated.id == sub.id
        assert reactivated.is_active is True
        assert reactivated.max_price_rub == 5000

    async def test_unknown_user_raises(self, db_session, subs_service) -> None:
        with pytest.raises(SubscriptionError, match="не найден"):
            await subs_service.create(
                db_session,
                telegram_id=999,
                origin_iata="KZN",
                destination_iata="VOG",
            )

    async def test_same_city_rejected(self, user_with_subscription, subs_service) -> None:
        session, _user, _sub = user_with_subscription
        with pytest.raises(SubscriptionError, match="совпадают"):
            await subs_service.create(
                session,
                telegram_id=42,
                origin_iata="KZN",
                destination_iata="KZN",
            )

    async def test_bad_iata_rejected(self, user_with_subscription, subs_service) -> None:
        session, _user, _sub = user_with_subscription
        with pytest.raises(SubscriptionError, match="IATA"):
            await subs_service.create(
                session,
                telegram_id=42,
                origin_iata="KZNA",
                destination_iata="VOG",
            )

    async def test_deactivate_other_users_subscription_fails(
        self, user_with_subscription, subs_service, users_service
    ) -> None:
        session, _user, sub = user_with_subscription
        await users_service.register(session, 43, username="other")
        assert (
            await subs_service.deactivate(
                session, telegram_id=43, subscription_id=sub.id
            )
            is False
        )
        # Owner can deactivate.
        assert (
            await subs_service.deactivate(
                session, telegram_id=42, subscription_id=sub.id
            )
            is True
        )


class TestRoutesServiceSync:
    async def test_first_sync_creates_routes(
        self, db_session, routes_service
    ) -> None:
        route = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        report = await routes_service.sync_result(db_session, _parse_result([route]))
        assert len(report.created) == 1
        assert report.price_changes == []
        assert report.disappeared == []
        assert report.total_in_snapshot == 1

    async def test_price_change_detected_on_second_sync(
        self, db_session, routes_service
    ) -> None:
        route = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        await routes_service.sync_result(db_session, _parse_result([route]))

        cheaper = route.model_copy(update={"max_price_rub": 7500})
        report = await routes_service.sync_result(db_session, _parse_result([cheaper]))
        assert report.created == []
        assert len(report.price_changes) == 1
        assert report.price_changes[0].old_price_rub == 9000
        assert report.price_changes[0].new_price_rub == 7500

    async def test_disappeared_route_is_deactivated(
        self, db_session, routes_service
    ) -> None:
        keep = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        gone = keep.model_copy(
            update={"destination_iata": "AER", "destination_name": "Сочи"}
        )
        await routes_service.sync_result(db_session, _parse_result([keep, gone]))

        report = await routes_service.sync_result(db_session, _parse_result([keep]))
        assert len(report.disappeared) == 1
        assert report.disappeared[0][0].destination_iata == "AER"

        # Second sync with the same snapshot → nothing disappears again.
        report2 = await routes_service.sync_result(db_session, _parse_result([keep]))
        assert report2.disappeared == []
        assert report2.unchanged_count == 1

    async def test_sync_is_idempotent(self, db_session, routes_service) -> None:
        route = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        first = await routes_service.sync_result(db_session, _parse_result([route]))
        second = await routes_service.sync_result(db_session, _parse_result([route]))
        assert len(first.created) == 1
        assert second.created == []
        assert second.price_changes == []
        assert second.unchanged_count == 1


class TestNotificationsMatching:
    async def test_new_route_matched_to_subscription(
        self, db_session, users_service, subs_service, routes_service, notifications_service
    ) -> None:
        """Fresh DB: user + subscription first, then the route appears."""
        await users_service.register(db_session, 42, username="ivan")
        sub = await subs_service.create(
            db_session,
            telegram_id=42,
            origin_iata="KZN",
            destination_iata="VOG",
        )
        route = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
            eligibility=[EligibilityCategory.ALL_RF_CITIZENS],
        )
        report = await routes_service.sync_result(db_session, _parse_result([route]))
        pending = await notifications_service.collect_from_sync(db_session, report)

        assert len(pending) == 1
        note = pending[0]
        assert note.telegram_id == 42
        assert note.kind == "new"
        assert note.dedup_key.startswith(f"{sub.id}:")
        assert "Казань → Волгоград" in note.text
        assert "9 000" in note.text

    async def test_price_threshold_filters_route(
        self, user_with_subscription, routes_service, notifications_service, subs_service
    ) -> None:
        session, _user, sub = user_with_subscription
        # Subscription with max price 5000: an expensive route must not notify.
        await subs_service.deactivate(session, telegram_id=42, subscription_id=sub.id)
        await subs_service.create(
            session,
            telegram_id=42,
            origin_iata="KZN",
            destination_iata="VOG",
            max_price_rub=5000,
        )
        expensive = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        report = await routes_service.sync_result(session, _parse_result([expensive]))
        pending = await notifications_service.collect_from_sync(session, report)
        assert pending == []

    async def test_other_direction_not_matched(
        self, user_with_subscription, routes_service, notifications_service
    ) -> None:
        """The reverse direction (VOG→KZN) must not match a KZN→VOG subscription."""
        session, _user, _sub = user_with_subscription
        existing = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        other = existing.model_copy(
            update={
                "origin_iata": "VOG",
                "origin_name": "Волгоград",
                "destination_iata": "KZN",
                "destination_name": "Казань",
            }
        )
        report = await routes_service.sync_result(
            session, _parse_result([existing, other])
        )
        pending = await notifications_service.collect_from_sync(session, report)
        assert pending == []

    async def test_price_change_notification(
        self, user_with_subscription, routes_service, notifications_service
    ) -> None:
        session, _user, _sub = user_with_subscription
        route = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        await routes_service.sync_result(session, _parse_result([route]))

        cheaper = route.model_copy(update={"max_price_rub": 7000})
        report = await routes_service.sync_result(session, _parse_result([cheaper]))
        pending = await notifications_service.collect_from_sync(session, report)

        assert len(pending) == 1
        assert pending[0].kind == "price_change"
        assert "9 000" in pending[0].text and "7 000" in pending[0].text

    async def test_disappeared_notification(
        self, user_with_subscription, routes_service, notifications_service
    ) -> None:
        session, _user, _sub = user_with_subscription
        keep = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="AER",
            destination_name="Сочи",
            max_price_rub=8000,
        )
        gone = keep.model_copy(
            update={
                "origin_iata": "KZN",
                "destination_iata": "VOG",
                "destination_name": "Волгоград",
            }
        )
        await routes_service.sync_result(session, _parse_result([keep, gone]))

        report = await routes_service.sync_result(session, _parse_result([keep]))
        pending = await notifications_service.collect_from_sync(session, report)
        assert len(pending) == 1
        assert pending[0].kind == "disappeared"
        assert "исчез" in pending[0].text


class FakeSender:
    """Records delivery attempts; configurable success."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[int, str]] = []

    async def __call__(self, telegram_id: int, text: str) -> bool:
        self.sent.append((telegram_id, text))
        return not self.fail


class TestNotificationsDispatch:
    async def _make_pending(self, db_session, routes_service, notifications_service):
        """Fresh DB: registered user + subscription, then a new route sync."""
        from app.services import SubscriptionsService as S
        from app.services import UserService as U

        await U().register(db_session, 42, username="ivan")
        await S().create(
            db_session,
            telegram_id=42,
            origin_iata="KZN",
            destination_iata="VOG",
        )
        route = SubsidizedRoute(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        report = await routes_service.sync_result(db_session, _parse_result([route]))
        return db_session, await notifications_service.collect_from_sync(db_session, report)

    async def test_dispatch_sends_and_journals(
        self, db_session, routes_service, notifications_service
    ) -> None:
        session, pending = await self._make_pending(
            db_session, routes_service, notifications_service
        )
        assert len(pending) == 1  # sanity: matcher produced a notification
        sender = FakeSender()
        stats = await notifications_service.dispatch(session, pending, sender)

        assert stats == DispatchStats(sent=1, failed=0, dedup_skipped=0)
        assert len(sender.sent) == 1
        rows = (
            (await session.execute(select(NotificationLogModel))).scalars().all()
        )
        assert len(rows) == 1
        assert rows[0].status == "sent"

    async def test_dispatch_is_idempotent_via_dedup(
        self, db_session, routes_service, notifications_service
    ) -> None:
        session, pending = await self._make_pending(
            db_session, routes_service, notifications_service
        )
        sender = FakeSender()
        first = await notifications_service.dispatch(session, pending, sender)
        second = await notifications_service.dispatch(session, pending, sender)

        assert first.sent == 1
        assert second.dedup_skipped == 1
        assert len(sender.sent) == 1  # no double delivery

    async def test_failed_delivery_recorded(
        self, db_session, routes_service, notifications_service
    ) -> None:
        session, pending = await self._make_pending(
            db_session, routes_service, notifications_service
        )
        stats = await notifications_service.dispatch(
            session, pending, FakeSender(fail=True)
        )
        assert stats.failed == 1
        assert stats.sent == 0

    async def test_sender_exception_does_not_abort_batch(
        self, db_session, routes_service, notifications_service
    ) -> None:
        class ExplodingSender:
            async def __call__(self, telegram_id: int, text: str) -> bool:
                raise RuntimeError("telegram down")

        session, pending = await self._make_pending(
            db_session, routes_service, notifications_service
        )
        stats = await notifications_service.dispatch(session, pending, ExplodingSender())
        assert stats.failed == 1
