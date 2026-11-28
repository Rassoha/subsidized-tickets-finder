"""Airline parsers package.

Public API:

    from app.parsers import get_parser, get_all_parsers, NordwindParser, ...

Concrete parsers live in sibling modules. The registry (``registry.py``) maps
airline ids to parser classes so the service layer can iterate over all airlines
without importing each parser explicitly.

Two transports exist:

  - httpx-based parsers (``AirlineParser``) for unprotected sites:
    Nordwind, Yakutia, and the Ural Airlines parser kept for fixture tests.
  - Playwright-based parsers (``PlaywrightAirlineParser``) for sites behind
    anti-bot protection or SPAs: Ural Airlines (live), S7, Aeroflot.
"""
from app.parsers.aeroflot import AeroflotParser
from app.parsers.base import AirlineParser, ParserError, RouteBuilder
from app.parsers.nordwind import NordwindParser
from app.parsers.playwright_base import (
    PlaywrightAirlineParser,
    PlaywrightFetchError,
)
from app.parsers.s7 import S7Parser
from app.parsers.ural_airlines import UralAirlinesParser
from app.parsers.ural_airlines_pw import UralAirlinesPlaywrightParser
from app.parsers.yakutia import YakutiaParser
from app.parsers.registry import get_all_parsers, get_parser, list_registered_airlines

__all__ = [
    "AirlineParser",
    "ParserError",
    "RouteBuilder",
    "NordwindParser",
    "UralAirlinesParser",
    "UralAirlinesPlaywrightParser",
    "YakutiaParser",
    "S7Parser",
    "AeroflotParser",
    "PlaywrightAirlineParser",
    "PlaywrightFetchError",
    "get_all_parsers",
    "get_parser",
    "list_registered_airlines",
]
