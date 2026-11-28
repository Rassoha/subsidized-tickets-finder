"""Pydantic response/request schemas for the REST API (v1)."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class Health(BaseModel):
    status: str
    db: bool
    version: str


class AirlineOut(BaseModel):
    id: str
    name: str
    iata: str
    icao: str
    subsidies_page_url: str


class ProgramOut(BaseModel):
    code: str
    title: str
    description: str
    eligible_categories: list[str]


class SeasonPeriodOut(BaseModel):
    start: date
    end: date


class RouteOut(BaseModel):
    id: int
    airline_id: str
    program: str
    origin_iata: str
    origin_name: str
    destination_iata: str
    destination_name: str
    max_price_rub: int | None = None
    transfer: bool
    transfer_via: list[str]
    season_periods: list[SeasonPeriodOut]
    eligibility: list[str]
    is_active: bool
    first_seen_at: datetime
    last_seen_at: datetime


class RoutePage(BaseModel):
    total: int
    items: list[RouteOut]


class SubscriptionOut(BaseModel):
    id: int
    user_id: int
    origin_iata: str
    destination_iata: str
    program_code: str | None = None
    max_price_rub: int | None = None
    is_active: bool
    created_at: datetime


class SubscriptionCreate(BaseModel):
    telegram_id: int = Field(..., description="Telegram user id")
    origin_iata: str = Field(..., min_length=3, max_length=3)
    destination_iata: str = Field(..., min_length=3, max_length=3)
    program_code: str | None = None
    max_price_rub: int | None = Field(None, gt=0)


class StatsOut(BaseModel):
    airlines: int
    active_routes: int
    programs: int
    users: int
    subscriptions: int
    notifications_sent: int
