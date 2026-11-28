"""Unit tests for domain models."""
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.models.domain import (
    AvailabilitySnapshot,
    EligibilityCategory,
    Program,
    SeasonPeriod,
    SubsidizedRoute,
)


class TestSeasonPeriod:
    def test_contains_inclusive_bounds(self) -> None:
        period = SeasonPeriod(start=date(2026, 1, 1), end=date(2026, 4, 30))
        assert period.contains(date(2026, 1, 1))
        assert period.contains(date(2026, 4, 30))
        assert period.contains(date(2026, 3, 15))
        assert not period.contains(date(2025, 12, 31))
        assert not period.contains(date(2026, 5, 1))

    def test_rejects_end_before_start(self) -> None:
        with pytest.raises(ValidationError):
            SeasonPeriod(start=date(2026, 5, 1), end=date(2026, 1, 1))


class TestSubsidizedRoute:
    def _make_route(self, **overrides) -> SubsidizedRoute:
        defaults = dict(
            airline_id="nordwind",
            program=Program.REGIONAL,
            origin_iata="kzn",
            origin_name="Казань",
            destination_iata="voG",
            destination_name="Волгоград",
            max_price_rub=9000,
        )
        defaults.update(overrides)
        return SubsidizedRoute(**defaults)

    def test_iata_codes_normalized_to_uppercase(self) -> None:
        route = self._make_route()
        assert route.origin_iata == "KZN"
        assert route.destination_iata == "VOG"

    def test_rejects_invalid_iata_length(self) -> None:
        with pytest.raises(ValidationError):
            self._make_route(origin_iata="KZN1")  # 4 chars

    def test_rejects_non_positive_price(self) -> None:
        with pytest.raises(ValidationError):
            self._make_route(max_price_rub=0)
        with pytest.raises(ValidationError):
            self._make_route(max_price_rub=-100)

    def test_is_active_on_without_periods_always_true(self) -> None:
        route = self._make_route(season_periods=[])
        assert route.is_active_on(date(2026, 1, 1))
        assert route.is_active_on(date(2026, 12, 31))

    def test_is_active_on_with_periods_respects_bounds(self) -> None:
        route = self._make_route(
            season_periods=[
                SeasonPeriod(start=date(2026, 1, 1), end=date(2026, 4, 30)),
                SeasonPeriod(start=date(2026, 10, 1), end=date(2026, 10, 25)),
            ]
        )
        assert route.is_active_on(date(2026, 3, 1))
        assert route.is_active_on(date(2026, 10, 15))
        assert not route.is_active_on(date(2026, 7, 1))


class TestAvailabilitySnapshot:
    def test_minimal_fields(self) -> None:
        from datetime import datetime, timezone

        snap = AvailabilitySnapshot(
            airline_id="nordwind",
            origin_iata="kzn",
            destination_iata="voG",
            depart_date=date(2026, 5, 10),
            available=True,
            observed_price_rub=8200,
            checked_at=datetime.now(timezone.utc),
        )
        assert snap.origin_iata == "KZN"
        assert snap.destination_iata == "VOG"
        assert snap.observed_price_rub == 8200

    def test_observed_price_optional(self) -> None:
        from datetime import datetime, timezone

        snap = AvailabilitySnapshot(
            airline_id="nordwind",
            origin_iata="KZN",
            destination_iata="VOG",
            depart_date=date(2026, 5, 10),
            available=False,
            checked_at=datetime.now(timezone.utc),
        )
        assert snap.observed_price_rub is None


class TestEligibilityCategory:
    def test_distinct_categories_have_distinct_values(self) -> None:
        values = [c.value for c in EligibilityCategory]
        assert len(values) == len(set(values))

    def test_known_categories_present(self) -> None:
        assert EligibilityCategory.YOUTH_UNDER_23 in EligibilityCategory
        assert EligibilityCategory.DFO_RESIDENTS in EligibilityCategory
        assert EligibilityCategory.ALL_RF_CITIZENS in EligibilityCategory


class TestProgram:
    def test_known_programs_present(self) -> None:
        assert Program.FAR_EAST in Program
        assert Program.KALININGRAD in Program
        assert Program.REGIONAL in Program
