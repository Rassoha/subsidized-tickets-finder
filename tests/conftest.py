"""Pytest configuration and shared fixtures."""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.models.db import Base
from app.models.domain import Program, SubsidizedRoute

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    """Directory containing HTML fixtures used by parser tests."""
    return FIXTURES_DIR


@pytest.fixture
def load_fixture():
    """Return a callable that loads a fixture file as text by relative path."""

    def _load(rel_path: str) -> str:
        path = FIXTURES_DIR / rel_path
        if not path.is_file():
            raise FileNotFoundError(f"Fixture not found: {path}")
        return path.read_text(encoding="utf-8")

    return _load


# ---------------------------------------------------------------------------
# Persistence fixtures: in-memory SQLite shared via a single pooled connection.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db_engine() -> AsyncIterator[AsyncEngine]:
    """Async engine over an in-memory SQLite database with schema created."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    # SQLite enforces foreign keys only when the per-connection pragma is on.
    @event.listens_for(engine.sync_engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Session bound to the schema-initialized in-memory database."""
    factory = async_sessionmaker(db_engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def seeded_session(db_session: AsyncSession) -> AsyncSession:
    """Session pre-seeded with one airline, one program and one route."""
    from app.models.db import AirlineModel, ProgramModel, RouteModel

    db_session.add(
        AirlineModel(
            id="nordwind",
            name="Nordwind Airlines",
            iata="N4",
            icao="NWS",
            subsidies_page_url="https://nordwindairlines.ru/ru/offers/subsidized-flights",
        )
    )
    db_session.add(
        ProgramModel(code="regional", title="Региональная программа", description="")
    )
    db_session.add(
        ProgramModel(code="kaliningrad", title="Калининградская программа", description="")
    )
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
    await db_session.flush()
    return db_session


@pytest.fixture
def make_route():
    """Factory for building ``SubsidizedRoute`` domain objects in tests."""

    def _make(**overrides) -> SubsidizedRoute:
        defaults = dict(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="KZN",
            origin_name="Казань",
            destination_iata="VOG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        defaults.update(overrides)
        return SubsidizedRoute(**defaults)

    return _make


@pytest.fixture
def today() -> date:
    return date.today()
