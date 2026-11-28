"""Unit tests for the RouteBuilder helper."""
from __future__ import annotations

from datetime import date

from app.parsers.base import RouteBuilder


class TestClean:
    def test_strips_outer_whitespace(self) -> None:
        assert RouteBuilder.clean("  hello  ") == "hello"

    def test_collapses_internal_whitespace(self) -> None:
        assert RouteBuilder.clean("a    b\tc") == "a b c"

    def test_replaces_non_breaking_spaces(self) -> None:
        assert RouteBuilder.clean("3\xa0800\xa0₽") == "3 800 ₽"

    def test_handles_none(self) -> None:
        assert RouteBuilder.clean(None) == ""  # type: ignore[arg-type]

    def test_handles_empty_string(self) -> None:
        assert RouteBuilder.clean("") == ""


class TestParseSeasonPeriods:
    def test_single_period_with_en_dash(self) -> None:
        result = RouteBuilder.parse_season_periods("01.01 – 30.04", year=2026)
        assert result == [(date(2026, 1, 1), date(2026, 4, 30))]

    def test_single_period_with_hyphen(self) -> None:
        result = RouteBuilder.parse_season_periods("01.01 - 30.04", year=2026)
        assert result == [(date(2026, 1, 1), date(2026, 4, 30))]

    def test_single_period_with_em_dash(self) -> None:
        result = RouteBuilder.parse_season_periods("01.01 — 30.04", year=2026)
        assert result == [(date(2026, 1, 1), date(2026, 4, 30))]

    def test_multiple_periods_separated_by_semicolon(self) -> None:
        result = RouteBuilder.parse_season_periods(
            "01.01 – 30.04; 01.10 – 25.10", year=2026
        )
        assert result == [
            (date(2026, 1, 1), date(2026, 4, 30)),
            (date(2026, 10, 1), date(2026, 10, 25)),
        ]

    def test_empty_input_returns_empty_list(self) -> None:
        assert RouteBuilder.parse_season_periods("", year=2026) == []
        assert RouteBuilder.parse_season_periods("   ", year=2026) == []

    def test_malformed_segments_skipped(self) -> None:
        # The "garbage" segment should be skipped silently, the valid one kept.
        result = RouteBuilder.parse_season_periods(
            "garbage; 01.10 – 25.10", year=2026
        )
        assert result == [(date(2026, 10, 1), date(2026, 10, 25))]

    def test_two_digit_year_inferred_from_argument(self) -> None:
        # If the source contains "01.01.26 – 30.04.26", we should still parse it.
        result = RouteBuilder.parse_season_periods(
            "01.01.26 – 30.04.26", year=2026
        )
        assert result == [(date(2026, 1, 1), date(2026, 4, 30))]

    def test_russian_textual_format_single_period(self) -> None:
        """Nordwind uses 'с 1 января по 30 ноября' for the Kaliningrad program."""
        result = RouteBuilder.parse_season_periods(
            "с 1 января по 30 ноября", year=2026
        )
        assert result == [(date(2026, 1, 1), date(2026, 11, 30))]

    def test_russian_textual_format_multi_period(self) -> None:
        """Mixed form: two textual periods separated by ';'."""
        result = RouteBuilder.parse_season_periods(
            "с 1 января по 30 апреля; с 1 сентября по 31 декабря",
            year=2026,
        )
        assert result == [
            (date(2026, 1, 1), date(2026, 4, 30)),
            (date(2026, 9, 1), date(2026, 12, 31)),
        ]

    def test_russian_textual_format_case_insensitive(self) -> None:
        """Months can appear in nominative or genitive case."""
        # Genitive (most common): "1 января"
        assert RouteBuilder.parse_season_periods(
            "с 1 января по 31 декабря", year=2026
        ) == [(date(2026, 1, 1), date(2026, 12, 31))]
        # Nominative: "1 январь"
        assert RouteBuilder.parse_season_periods(
            "с 1 январь по 31 декабрь", year=2026
        ) == [(date(2026, 1, 1), date(2026, 12, 31))]

    def test_falls_back_to_numeric_if_not_russian(self) -> None:
        """If the text is not Russian, the numeric parser handles it."""
        result = RouteBuilder.parse_season_periods(
            "01.01 – 30.04", year=2026
        )
        assert result == [(date(2026, 1, 1), date(2026, 4, 30))]
