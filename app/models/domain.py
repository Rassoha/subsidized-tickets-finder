"""Domain models for the subsidized flights tracker.

These are pure data structures (Pydantic v2 models) used across parsers,
services and the persistence layer. They are framework-agnostic — no SQLAlchemy
or HTTP-specific code lives here.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, HttpUrl, field_validator


class Program(StrEnum):
    """Federal subsidy programs of the Russian Ministry of Transport."""

    FAR_EAST = "far_east"
    FAR_EAST_DFO_RESIDENTS = "far_east_dfo_residents"
    KALININGRAD = "kaliningrad"
    SIMFEROPOL = "simferopol"
    REGIONAL = "regional"
    DFO_SOCIAL = "dfo_social"
    ARCTIC = "arctic"
    NORTH_CAUCASUS = "north_caucasus"
    OCEAN_CAMP = "ocean_camp"


class EligibilityCategory(StrEnum):
    """Eligibility categories that grant access to subsidized tickets."""

    YOUTH_UNDER_23 = "youth_under_23"
    FEMALE_55_PLUS = "female_55_plus"
    MALE_60_PLUS = "male_60_plus"
    DISABLED_GROUP_1 = "disabled_group_1"
    DISABLED_CHILDREN = "disabled_children"
    DISABLED_FROM_CHILDHOOD_2_3 = "disabled_from_childhood_2_3"
    LARGE_FAMILY = "large_family"
    MILITARY_CADET = "military_cadet"
    DFO_RESIDENTS = "dfo_residents"
    SVO_VETERANS_DFO = "svo_veterans_dfo"
    KALININGRAD_RESIDENTS = "kaliningrad_residents"
    KALININGRAD_STUDENTS = "kaliningrad_students"
    ARCTIC_RESIDENTS = "arctic_residents"
    OCEAN_CAMP_VOUCHER = "ocean_camp_voucher"
    ALL_RF_CITIZENS = "all_rf_citizens"


class AirlineInfo(BaseModel):
    """Static information about an airline."""

    id: str = Field(..., description="Stable internal id, e.g. 'nordwind'")
    name: str = Field(..., description="Display name, e.g. 'Nordwind Airlines'")
    iata: str = Field(..., min_length=2, max_length=2)
    icao: str = Field(..., min_length=3, max_length=3)
    subsidies_page_url: HttpUrl
    booking_url_pattern: str | None = None


class SeasonPeriod(BaseModel):
    """A date range during which a subsidized route is offered."""

    start: date
    end: date

    def contains(self, target: date) -> bool:
        return self.start <= target <= self.end

    @field_validator("end")
    @classmethod
    def _end_after_start(cls, v: date, info) -> date:
        start = info.data.get("start")
        if start and v < start:
            raise ValueError(f"end ({v}) must be >= start ({start})")
        return v


class SubsidizedRoute(BaseModel):
    """A subsidized route offered by a specific airline under a program.

    A route is the static declaration: "airline X flies from A to B under
    program Y at most for price Z". Availability of tickets for specific dates
    is tracked separately via ``AvailabilitySnapshot``.
    """

    airline_id: str
    program: Program
    origin_iata: str = Field(..., min_length=3, max_length=3)
    origin_name: str
    destination_iata: str = Field(..., min_length=3, max_length=3)
    destination_name: str
    # ``None`` when the airline declares the route without a published price
    # cap (S7 lists directions only; the price appears in the booking flow).
    max_price_rub: int | None = Field(None, ge=1)
    transfer: bool = False
    transfer_via: list[str] = Field(default_factory=list)
    season_periods: list[SeasonPeriod] = Field(default_factory=list)
    eligibility: list[EligibilityCategory] = Field(default_factory=list)
    source_url: HttpUrl | None = None

    def is_active_on(self, target: date) -> bool:
        """Return True if any of the season periods covers ``target``."""
        if not self.season_periods:
            return True
        return any(p.contains(target) for p in self.season_periods)

    @field_validator("origin_iata", "destination_iata")
    @classmethod
    def _iata_upper(cls, v: str) -> str:
        return v.upper()


class AvailabilitySnapshot(BaseModel):
    """A point-in-time observation of ticket availability for a route.

    Parsers produce these when they check the booking page of an airline for
    a specific date. The combination ``route_key + checked_at`` is unique.
    """

    airline_id: str
    origin_iata: str
    destination_iata: str
    depart_date: date
    available: bool
    observed_price_rub: int | None = None
    checked_at: datetime

    @field_validator("origin_iata", "destination_iata")
    @classmethod
    def _iata_upper(cls, v: str) -> str:
        return v.upper()


class ParseResult(BaseModel):
    """Result of a single parser run for one airline.

    A run produces the full list of currently-known subsidized routes for the
    airline. Diffs against the previous run (new routes, disappeared routes,
    price changes) are computed by the service layer.
    """

    airline_id: str
    fetched_at: datetime
    routes: list[SubsidizedRoute]
    parser_version: str
    source_url: HttpUrl

    @property
    def route_count(self) -> int:
        return len(self.routes)
