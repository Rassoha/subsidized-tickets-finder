"""Bot-side dependency wiring: sessions and services for handlers."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import create_engine, create_session_factory

_engine = None
_session_factory = None


def _factory():
    global _engine, _session_factory  # noqa: PLW0603
    if _session_factory is None:
        _engine = create_engine()
        _session_factory = create_session_factory(_engine)
    return _session_factory


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    """Per-update database session (commit on success)."""
    factory = _factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
