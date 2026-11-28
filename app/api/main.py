"""FastAPI application factory (read-only data API + Swagger UI).

Run locally:
    uvicorn app.api.main:app --reload

The interactive OpenAPI docs live at ``/docs``.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import app_version, get_session
from app.api.routes import router as api_v1_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Engine/session factory are created lazily on first use (see deps.py) —
    # nothing to warm up here.
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Aviasubsidy Tracker API",
        description=(
            "Данные о субсидированных авиаперевозках российских авиакомпаний: "
            "маршруты, программы, цены. Обновляется парсерами раз в 30 минут."
        ),
        version=app_version(),
        lifespan=lifespan,
    )
    app.include_router(api_v1_router)

    @app.get("/health")
    async def health(session: AsyncSession = Depends(get_session)) -> dict:
        # Connectivity probe through the SAME session dependency the rest of
        # the API uses, so /health reflects what clients actually get.
        try:
            await session.execute(text("SELECT 1"))
            db_ok = True
        except Exception:  # noqa: BLE001 — health must never raise
            db_ok = False
        return {"status": "ok", "db": db_ok, "version": app_version()}

    return app


app = create_app()
