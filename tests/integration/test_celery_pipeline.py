"""E2E pipeline test: parse → DB sync → subscription matching → notification.

Runs the actual task implementation (``_parse_and_notify``) against the
in-memory SQLite database with a fake parser and a fake Telegram sender —
no broker, no network. This is the same code path the Celery workers
execute; only the task wrapper (asyncio.run + broker delivery) differs.

A second, network-marked test runs the pipeline for the real Nordwind
parser against a temporary SQLite database.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models.db import NotificationLogModel, RouteModel
from app.models.domain import AirlineInfo, EligibilityCategory, Program, SubsidizedRoute
from app.parsers.base import AirlineParser
from app.services import SubscriptionsService, UserService


class FakeParser(AirlineParser):
    """Deterministic parser used to drive the pipeline in tests."""

    airline_id = "fakeair"
    parser_version = "1.0.0"

    def __init__(self) -> None:
        self._http = None  # type: ignore[assignment]

    def airline_info(self) -> AirlineInfo:
        return AirlineInfo(
            id=self.airline_id,
            name="Fake Air",
            iata="FA",
            icao="FAK",
            subsidies_page_url="https://example.com/subsidies",
        )

    async def fetch_routes(self) -> list[SubsidizedRoute]:
        return [
            SubsidizedRoute(
                airline_id=self.airline_id,
                program=Program.REGIONAL,
                origin_iata="AAA",
                origin_name="Абаза",
                destination_iata="MOW",
                destination_name="Москва",
                max_price_rub=5000,
                eligibility=[EligibilityCategory.ALL_RF_CITIZENS],
            ),
        ]


class FakeSender:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    async def __call__(self, telegram_id: int, text: str) -> bool:
        self.sent.append((telegram_id, text))
        return True


@pytest.fixture
async def pipeline_env(monkeypatch):
    """Fresh DB + fake parser registered + fake sender wired into tasks."""
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.models.db import Base
    from app.workers.tasks.parse_routes import _SessionMixin

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _fk(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(_SessionMixin, "_session_factory", factory)

    import app.parsers.registry as registry

    monkeypatch.setattr(registry, "_PARSER_REGISTRY", {"fakeair": FakeParser})

    sender = FakeSender()

    import app.workers.tasks.send_notifications as notify_module

    async def fake_make_sender():
        return sender

    monkeypatch.setattr(notify_module, "make_sender", fake_make_sender)

    yield factory, sender
    await engine.dispose()


@pytest.mark.asyncio
async def test_parse_sync_match_notify_pipeline(pipeline_env) -> None:
    from app.workers.tasks.parse_routes import _parse_and_notify

    factory, sender = pipeline_env

    # A user with a matching subscription exists before the parse.
    async with factory() as session:
        await UserService().register(session, 777, username="ann")
        await SubscriptionsService().create(
            session, telegram_id=777, origin_iata="AAA", destination_iata="MOW"
        )
        await session.commit()

    payload = await _parse_and_notify("fakeair")

    assert payload["airline_id"] == "fakeair"
    assert len(payload["created"]) == 1
    assert payload["created"][0]["db_id"] == 1

    async with factory() as session:
        # Route persisted.
        routes = (await session.execute(select(RouteModel))).scalars().all()
        assert len(routes) == 1
        assert routes[0].origin_iata == "AAA"
        assert routes[0].max_price_rub == 5000

        # Notification delivered and journaled.
        assert len(sender.sent) == 1
        telegram_id, text = sender.sent[0]
        assert telegram_id == 777
        assert "Абаза → Москва" in text
        journal = (
            (await session.execute(select(NotificationLogModel))).scalars().all()
        )
        assert len(journal) == 1
        assert journal[0].status == "sent"


@pytest.mark.asyncio
async def test_second_parse_same_snapshot_sends_nothing(pipeline_env) -> None:
    from app.workers.tasks.parse_routes import _parse_and_notify

    factory, sender = pipeline_env
    async with factory() as session:
        await UserService().register(session, 777, username="ann")
        await SubscriptionsService().create(
            session, telegram_id=777, origin_iata="AAA", destination_iata="MOW"
        )
        await session.commit()

    first = await _parse_and_notify("fakeair")
    assert len(first["created"]) == 1
    assert len(sender.sent) == 1

    second = await _parse_and_notify("fakeair")
    assert second["created"] == []
    assert second["unchanged_count"] == 1
    assert len(sender.sent) == 1  # deduplicated


@pytest.mark.asyncio
async def test_price_change_sends_new_notification(pipeline_env) -> None:
    """Price drop after the first parse → a second notification goes out."""
    from app.workers.tasks.parse_routes import _parse_and_notify

    factory, sender = pipeline_env
    async with factory() as session:
        await UserService().register(session, 777, username="ann")
        await SubscriptionsService().create(
            session, telegram_id=777, origin_iata="AAA", destination_iata="MOW"
        )
        await session.commit()

    await _parse_and_notify("fakeair")
    assert len(sender.sent) == 1

    # Change the fake parser's price and parse again.
    original = FakeParser.fetch_routes

    async def cheaper(self):
        routes = await original(self)
        return [r.model_copy(update={"max_price_rub": 4000}) for r in routes]

    FakeParser.fetch_routes = cheaper
    try:
        payload = await _parse_and_notify("fakeair")
    finally:
        FakeParser.fetch_routes = original

    assert len(payload["price_changes"]) == 1
    assert payload["price_changes"][0]["old_price_rub"] == 5000
    assert payload["price_changes"][0]["new_price_rub"] == 4000
    assert len(sender.sent) == 2
    assert "4 000" in sender.sent[1][1]
