"""Async database engine and session factory.

The engine URL comes from ``Settings.db_url``: the ``DATABASE_URL`` override
when set (PostgreSQL in production, a local SQLite file for a no-Docker run),
otherwise the ``postgres_*`` parts are assembled. Repositories receive an
``AsyncSession`` and never touch the engine directly, which keeps them
testable against in-memory SQLite.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings


def create_engine(url: str | None = None) -> AsyncEngine:
    """Create an async SQLAlchemy engine.

    ``pool_pre_ping`` guards against stale connections after Postgres restarts
    in long-running workers.
    """
    return create_async_engine(
        url or settings.db_url,
        pool_pre_ping=True,
        echo=False,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Session factory with explicit commit semantics.

    ``expire_on_commit=False`` keeps ORM objects usable after commit without
    additional SELECTs — repositories return plain values / domain models, so
    detached instances never leak to callers.
    """
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
