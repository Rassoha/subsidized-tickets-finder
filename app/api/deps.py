"""FastAPI dependencies: database session and service wiring."""
from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import create_engine, create_session_factory

#: Module-level engine shared by the API process. Tests override the
#: ``get_session`` dependency instead of touching this.
_engine = None
_session_factory = None


def _init() -> None:
    global _engine, _session_factory  # noqa: PLW0603
    if _engine is None:
        _engine = create_engine()
        _session_factory = create_session_factory(_engine)


async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield a database session per request."""
    _init()
    async with _session_factory() as session:
        yield session


async def check_db() -> bool:
    """Cheap connectivity probe for /health."""
    _init()
    try:
        from sqlalchemy import text

        async with _engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 — health must never raise
        return False


def app_version() -> str:
    return "0.1.0"


__all__ = ["get_session", "check_db", "app_version", "settings"]
