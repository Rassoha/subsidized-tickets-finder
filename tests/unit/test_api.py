"""Unit tests for the REST API (httpx AsyncClient over the ASGI app).

The ``get_session`` dependency is overridden to yield sessions from the
in-memory SQLite database — the API code itself runs unmodified.
"""
from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.main import create_app


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
async def client(app, db_session: AsyncSession):
    async def _override_session():
        yield db_session

    app.dependency_overrides[get_session] = _override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


class TestHealth:
    async def test_health_ok(self, client: AsyncClient) -> None:
        response = await client.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["db"] is True
        assert body["version"]


class TestReference:
    async def test_airlines_empty_then_listed(self, client, db_session) -> None:
        from app.models.db import AirlineModel

        db_session.add(
            AirlineModel(
                id="nordwind",
                name="Nordwind Airlines",
                iata="N4",
                icao="NWS",
                subsidies_page_url="https://example.com",
            )
        )
        await db_session.flush()

        response = await client.get("/api/v1/airlines")
        assert response.status_code == 200
        airlines = response.json()
        assert len(airlines) == 1
        assert airlines[0]["id"] == "nordwind"

    async def test_programs_seeded_by_sync_become_visible(
        self, client, db_session
    ) -> None:
        from app.repositories.reference_repo import ReferenceRepository

        await ReferenceRepository().ensure_programs(db_session)
        response = await client.get("/api/v1/programs")
        assert response.status_code == 200
        codes = {p["code"] for p in response.json()}
        assert "kaliningrad" in codes and "far_east" in codes


class TestRoutesSearch:
    @pytest.fixture
    async def seeded_airline(self, db_session: AsyncSession):
        from app.models.db import AirlineModel, ProgramModel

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

    async def test_routes_pagination_and_filters(
        self, client, db_session, make_route, seeded_airline
    ) -> None:
        from app.repositories.routes_repo import RoutesRepository

        repo = RoutesRepository()
        await repo.upsert(
            db_session, make_route(origin_iata="KGD", destination_iata="MOW", max_price_rub=3800)
        )
        await repo.upsert(
            db_session, make_route(origin_iata="KGD", destination_iata="LED", max_price_rub=4200)
        )
        await repo.upsert(
            db_session,
            make_route(
                origin_iata="KZN",
                destination_iata="VOG",
                max_price_rub=9000,
            ),
        )

        response = await client.get("/api/v1/routes", params={"origin": "kgd"})
        assert response.status_code == 200
        page = response.json()
        assert page["total"] == 2
        assert all(item["origin_iata"] == "KGD" for item in page["items"])

        response = await client.get(
            "/api/v1/routes", params={"max_price": 5000, "limit": 1, "offset": 0}
        )
        page = response.json()
        assert page["total"] == 2
        assert len(page["items"]) == 1
        assert page["items"][0]["max_price_rub"] <= 5000

    async def test_route_without_price_is_returned(
        self, client, db_session, make_route, seeded_airline
    ) -> None:
        from app.repositories.routes_repo import RoutesRepository

        await RoutesRepository().upsert(
            db_session,
            make_route(origin_iata="VVO", destination_iata="MOW", max_price_rub=None),
        )
        response = await client.get("/api/v1/routes", params={"origin": "VVO"})
        items = response.json()["items"]
        assert items[0]["max_price_rub"] is None

    async def test_get_route_404(self, client) -> None:
        response = await client.get("/api/v1/routes/999")
        assert response.status_code == 404


class TestSubscriptions:
    async def test_create_and_list_subscription(self, client) -> None:
        response = await client.post(
            "/api/v1/subscriptions",
            json={
                "telegram_id": 42,
                "origin_iata": "led",
                "destination_iata": "KGD",
                "max_price_rub": 5000,
            },
        )
        assert response.status_code == 201
        sub = response.json()
        assert sub["origin_iata"] == "LED"
        assert sub["is_active"] is True

        listing = await client.get(
            "/api/v1/subscriptions", params={"telegram_id": 42}
        )
        assert listing.status_code == 200
        assert len(listing.json()) == 1

    async def test_duplicate_subscription_409(self, client) -> None:
        payload = {
            "telegram_id": 42,
            "origin_iata": "LED",
            "destination_iata": "KGD",
        }
        first = await client.post("/api/v1/subscriptions", json=payload)
        assert first.status_code == 201
        second = await client.post("/api/v1/subscriptions", json=payload)
        assert second.status_code == 409

    async def test_same_cities_422(self, client) -> None:
        response = await client.post(
            "/api/v1/subscriptions",
            json={"telegram_id": 42, "origin_iata": "LED", "destination_iata": "LED"},
        )
        assert response.status_code == 422

    async def test_deactivate_204_then_404(self, client) -> None:
        created = await client.post(
            "/api/v1/subscriptions",
            json={"telegram_id": 42, "origin_iata": "LED", "destination_iata": "KGD"},
        )
        sub_id = created.json()["id"]

        gone = await client.delete(
            f"/api/v1/subscriptions/{sub_id}", params={"telegram_id": 42}
        )
        assert gone.status_code == 204

        again = await client.delete(
            f"/api/v1/subscriptions/{sub_id}", params={"telegram_id": 42}
        )
        assert again.status_code == 404

    async def test_deactivate_foreign_subscription_404(self, client) -> None:
        created = await client.post(
            "/api/v1/subscriptions",
            json={"telegram_id": 42, "origin_iata": "LED", "destination_iata": "KGD"},
        )
        sub_id = created.json()["id"]
        stranger = await client.delete(
            f"/api/v1/subscriptions/{sub_id}", params={"telegram_id": 999}
        )
        assert stranger.status_code == 404


class TestStats:
    async def test_stats_shape(self, client) -> None:
        response = await client.get("/api/v1/stats")
        assert response.status_code == 200
        body = response.json()
        for key in (
            "airlines",
            "active_routes",
            "programs",
            "users",
            "subscriptions",
            "notifications_sent",
        ):
            assert key in body
