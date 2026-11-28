"""REST API v1 endpoints (see docs/api_contracts.md for the contract)."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import get_session
from app.api.schemas import (
    AirlineOut,
    ProgramOut,
    RouteOut,
    RoutePage,
    SeasonPeriodOut,
    StatsOut,
    SubscriptionCreate,
    SubscriptionOut,
)
from app.models.db import (
    AirlineModel,
    NotificationLogModel,
    ProgramModel,
    RouteModel,
    SubscriptionModel,
    UserModel,
)
from app.repositories.routes_repo import RoutesRepository
from app.services import (
    SubscriptionError,
    SubscriptionsService,
    UserService,
)

router = APIRouter(prefix="/api/v1")

_routes_repo = RoutesRepository()


def _route_out(model: RouteModel) -> RouteOut:
    from app.repositories.routes_repo import RoutesRepository

    domain = RoutesRepository.to_domain(model)
    return RouteOut(
        id=model.id,
        airline_id=domain.airline_id,
        program=domain.program.value,
        origin_iata=domain.origin_iata,
        origin_name=domain.origin_name,
        destination_iata=domain.destination_iata,
        destination_name=domain.destination_name,
        max_price_rub=domain.max_price_rub,
        transfer=domain.transfer,
        transfer_via=domain.transfer_via,
        season_periods=[
            SeasonPeriodOut(start=p.start, end=p.end) for p in domain.season_periods
        ],
        eligibility=[e.value for e in domain.eligibility],
        is_active=model.is_active,
        first_seen_at=model.first_seen_at,
        last_seen_at=model.last_seen_at,
    )


# ----- Reference data ---------------------------------------------------------


@router.get("/airlines", response_model=list[AirlineOut])
async def list_airlines(session: AsyncSession = Depends(get_session)) -> list:
    result = await session.scalars(select(AirlineModel).order_by(AirlineModel.id))
    return [
        AirlineOut(
            id=m.id,
            name=m.name,
            iata=m.iata,
            icao=m.icao,
            subsidies_page_url=m.subsidies_page_url,
        )
        for m in result.all()
    ]


@router.get("/programs", response_model=list[ProgramOut])
async def list_programs(session: AsyncSession = Depends(get_session)) -> list:
    result = await session.scalars(select(ProgramModel).order_by(ProgramModel.code))
    return [
        ProgramOut(
            code=m.code,
            title=m.title,
            description=m.description,
            eligible_categories=list(m.eligible_categories or []),
        )
        for m in result.all()
    ]


# ----- Routes -----------------------------------------------------------------


@router.get("/routes", response_model=RoutePage)
async def search_routes(
    origin: str | None = Query(None, min_length=3, max_length=3),
    destination: str | None = Query(None, min_length=3, max_length=3),
    program: str | None = None,
    airline: str | None = None,
    max_price: int | None = Query(None, gt=0),
    active_only: bool = True,
    limit: int = Query(50, gt=0, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> RoutePage:
    models, total = await _routes_repo.search(
        session,
        origin_iata=origin,
        destination_iata=destination,
        program_code=program,
        airline_id=airline,
        max_price_rub=max_price,
        active_only=active_only,
        limit=limit,
        offset=offset,
    )
    return RoutePage(total=total, items=[_route_out(m) for m in models])


@router.get("/routes/{route_id}", response_model=RouteOut)
async def get_route(
    route_id: int, session: AsyncSession = Depends(get_session)
) -> RouteOut:
    model = await _routes_repo.get(session, route_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Маршрут не найден")
    return _route_out(model)


# ----- Subscriptions ----------------------------------------------------------


@router.get("/subscriptions", response_model=list[SubscriptionOut])
async def list_subscriptions(
    telegram_id: int,
    session: AsyncSession = Depends(get_session),
) -> list:
    service = SubscriptionsService()
    subs = await service.list_for_user(session, telegram_id)
    return [
        SubscriptionOut(
            id=s.id,
            user_id=s.user_id,
            origin_iata=s.origin_iata,
            destination_iata=s.destination_iata,
            program_code=s.program_code,
            max_price_rub=s.max_price_rub,
            is_active=s.is_active,
            created_at=s.created_at,
        )
        for s in subs
    ]


@router.post("/subscriptions", response_model=SubscriptionOut, status_code=201)
async def create_subscription(
    payload: SubscriptionCreate, session: AsyncSession = Depends(get_session)
) -> SubscriptionOut:
    service = SubscriptionsService()
    user_service = UserService()
    # The API allows creating a subscription for a user that has not used the
    # bot yet — register them implicitly (idempotent).
    await user_service.register(session, payload.telegram_id)
    try:
        sub = await service.create(
            session,
            telegram_id=payload.telegram_id,
            origin_iata=payload.origin_iata,
            destination_iata=payload.destination_iata,
            program_code=payload.program_code,
            max_price_rub=payload.max_price_rub,
        )
    except SubscriptionError as exc:
        message = str(exc)
        status = 409 if "уже существует" in message else 422
        raise HTTPException(status_code=status, detail=message) from exc
    return SubscriptionOut(
        id=sub.id,
        user_id=sub.user_id,
        origin_iata=sub.origin_iata,
        destination_iata=sub.destination_iata,
        program_code=sub.program_code,
        max_price_rub=sub.max_price_rub,
        is_active=sub.is_active,
        created_at=sub.created_at,
    )


@router.delete("/subscriptions/{subscription_id}", status_code=204)
async def deactivate_subscription(
    subscription_id: int,
    telegram_id: int,
    session: AsyncSession = Depends(get_session),
) -> None:
    service = SubscriptionsService()
    ok = await service.deactivate(
        session, telegram_id=telegram_id, subscription_id=subscription_id
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Подписка не найдена")


# ----- Stats ------------------------------------------------------------------


@router.get("/stats", response_model=StatsOut)
async def stats(session: AsyncSession = Depends(get_session)) -> StatsOut:
    async def count(model, *conditions) -> int:
        stmt = select(func.count()).select_from(model)
        if conditions:
            stmt = stmt.where(*conditions)
        return int(await session.scalar(stmt) or 0)

    return StatsOut(
        airlines=await count(AirlineModel),
        active_routes=await count(RouteModel, RouteModel.is_active.is_(True)),
        programs=await count(ProgramModel),
        users=await count(UserModel),
        subscriptions=await count(
            SubscriptionModel, SubscriptionModel.is_active.is_(True)
        ),
        notifications_sent=await count(
            NotificationLogModel, NotificationLogModel.status == "sent"
        ),
    )
