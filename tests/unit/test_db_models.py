"""Unit tests for SQLAlchemy models: constraints and basic CRUD.

Runs against in-memory SQLite (see conftest). Constraint semantics that
differ between SQLite and PostgreSQL (e.g. NULL distinctness in unique
constraints) are tested at the service layer or documented in the DDL.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import (
    AirlineModel,
    NotificationLogModel,
    ProgramModel,
    RouteModel,
    SubscriptionModel,
    UserModel,
)


class TestSchemaCreation:
    async def test_all_six_tables_created(self, db_session: AsyncSession) -> None:
        for table in (
            "airlines",
            "programs",
            "routes",
            "users",
            "subscriptions",
            "notifications_log",
        ):
            result = await db_session.execute(
                text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type='table' AND name=:table"
                ),
                {"table": table},
            )
            assert result.scalar() == table, f"table {table} missing"

    async def test_seed_roundtrip(self, db_session: AsyncSession) -> None:
        db_session.add(
            AirlineModel(
                id="nordwind",
                name="Nordwind Airlines",
                iata="N4",
                icao="NWS",
                subsidies_page_url="https://example.com/subsidies",
            )
        )
        db_session.add(ProgramModel(code="regional", title="Региональная"))
        await db_session.flush()

        airline = await db_session.get(AirlineModel, "nordwind")
        assert airline is not None
        assert airline.is_active is True
        assert airline.iata == "N4"


class TestConstraints:
    async def _seed_route(self, session: AsyncSession, **overrides) -> None:
        params = dict(
            airline_id="nordwind",
            program_code="regional",
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        params.update(overrides)
        session.add(RouteModel(**params))
        await session.flush()

    async def test_routes_natural_key_unique(
        self, seeded_session: AsyncSession
    ) -> None:
        with pytest.raises(IntegrityError):
            await self._seed_route(seeded_session)
        await seeded_session.rollback()

    async def test_routes_price_must_be_positive(
        self, seeded_session: AsyncSession
    ) -> None:
        with pytest.raises(IntegrityError):
            await self._seed_route(seeded_session, max_price_rub=0)

    async def test_route_requires_existing_airline(
        self, db_session: AsyncSession
    ) -> None:
        db_session.add(
            ProgramModel(code="regional", title="Региональная")
        )
        await db_session.flush()
        with pytest.raises(IntegrityError):
            await self._seed_route(db_session)

    async def test_user_telegram_id_unique(self, db_session: AsyncSession) -> None:
        db_session.add(UserModel(telegram_id=111))
        await db_session.flush()
        db_session.add(UserModel(telegram_id=111))
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()

    async def test_subscription_requires_user(self, db_session: AsyncSession) -> None:
        db_session.add(
            SubscriptionModel(
                user_id=999,
                origin_iata="KZN",
                destination_iata="VOG",
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()

    async def test_notifications_dedup_key_unique(
        self, db_session: AsyncSession
    ) -> None:
        db_session.add(UserModel(telegram_id=1))
        db_session.add(
            AirlineModel(
                id="nordwind",
                name="Nordwind Airlines",
                iata="N4",
                icao="NWS",
                subsidies_page_url="https://example.com",
            )
        )
        db_session.add(ProgramModel(code="regional", title="Региональная"))
        await db_session.flush()
        db_session.add(
            RouteModel(
                airline_id="nordwind",
                program_code="regional",
                origin_iata="KZN",
                origin_name="Казань",
                destination_iata="VOG",
                destination_name="Волгоград",
                max_price_rub=9000,
            )
        )
        db_session.add(
            SubscriptionModel(user_id=1, origin_iata="KZN", destination_iata="VOG")
        )
        await db_session.flush()

        db_session.add(
            NotificationLogModel(
                subscription_id=1, route_id=1, dedup_key="1:9000:2026-11"
            )
        )
        await db_session.flush()
        db_session.add(
            NotificationLogModel(
                subscription_id=1, route_id=1, dedup_key="1:9000:2026-11"
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()


class TestJsonFields:
    async def test_route_json_roundtrip(self, seeded_session: AsyncSession) -> None:
        route = await seeded_session.get(RouteModel, 1)
        route.season_periods = [{"start": "2026-01-01", "end": "2026-04-30"}]
        route.eligibility = ["all_rf_citizens"]
        route.transfer_via = ["MOW"]
        await seeded_session.flush()

        fresh = await seeded_session.get(RouteModel, 1)
        assert fresh.season_periods == [{"start": "2026-01-01", "end": "2026-04-30"}]
        assert fresh.eligibility == ["all_rf_citizens"]
        assert fresh.transfer_via == ["MOW"]
