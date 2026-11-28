"""Unit tests for the parser registry."""
from __future__ import annotations

import pytest

from app.parsers import (
    NordwindParser,
    UralAirlinesParser,
    YakutiaParser,
    get_all_parsers,
    get_parser,
    list_registered_airlines,
)
from app.parsers.base import AirlineParser


class TestRegistry:
    def test_list_registered_airlines_contains_known_parsers(self) -> None:
        ids = set(list_registered_airlines())
        assert {"nordwind", "yakutia", "ural_airlines"}.issubset(ids)

    def test_get_parser_returns_correct_class(self) -> None:
        assert isinstance(get_parser("nordwind"), NordwindParser)
        assert isinstance(get_parser("yakutia"), YakutiaParser)
        assert isinstance(get_parser("ural_airlines"), UralAirlinesParser)

    def test_get_parser_unknown_id_raises_keyerror(self) -> None:
        with pytest.raises(KeyError, match="No parser registered"):
            get_parser("nonexistent_airline")

    def test_get_all_parsers_returns_instances(self) -> None:
        parsers = get_all_parsers()
        assert len(parsers) >= 3
        assert all(isinstance(p, AirlineParser) for p in parsers)

    def test_get_all_parsers_returns_distinct_airlines(self) -> None:
        parsers = get_all_parsers()
        airline_ids = [p.airline_id for p in parsers]
        assert len(airline_ids) == len(set(airline_ids)), "Duplicate airline ids"

    def test_get_all_parsers_order_is_stable(self) -> None:
        """The registry is a dict — insertion order is preserved across calls."""
        first_run = [p.airline_id for p in get_all_parsers()]
        second_run = [p.airline_id for p in get_all_parsers()]
        assert first_run == second_run
