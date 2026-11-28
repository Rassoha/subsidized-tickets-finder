"""Airline parsers package.

Public API:

    from app.parsers import get_parser, get_all_parsers, NordwindParser, ...

Concrete parsers live in sibling modules. The registry (``registry.py``) maps
airline ids to parser classes so the service layer can iterate over all airlines
without importing each parser explicitly.
"""
from app.parsers.base import AirlineParser, ParserError, RouteBuilder
from app.parsers.nordwind import NordwindParser
from app.parsers.ural_airlines import UralAirlinesParser
from app.parsers.yakutia import YakutiaParser
from app.parsers.registry import get_all_parsers, get_parser, list_registered_airlines

__all__ = [
    "AirlineParser",
    "ParserError",
    "RouteBuilder",
    "NordwindParser",
    "UralAirlinesParser",
    "YakutiaParser",
    "get_all_parsers",
    "get_parser",
    "list_registered_airlines",
]
