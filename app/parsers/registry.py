"""Registry of all known airline parsers.

The registry maps an airline id to its parser class. The service layer uses
``get_all_parsers()`` to iterate over every airline without importing each
parser module explicitly.

To add a new airline parser:

  1. Create ``app/parsers/<airline>.py`` with a class inheriting ``AirlineParser``.
  2. Set the ``airline_id`` class attribute to a stable lowercase id.
  3. Register it in ``_PARSER_REGISTRY`` below.
  4. Export it from ``app/parsers/__init__.py``.

No other code needs to change — the scheduler, services and tests will pick up
the new parser automatically.
"""
from __future__ import annotations

from app.parsers.base import AirlineParser
from app.parsers.nordwind import NordwindParser
from app.parsers.ural_airlines import UralAirlinesParser
from app.parsers.yakutia import YakutiaParser

_PARSER_REGISTRY: dict[str, type[AirlineParser]] = {
    NordwindParser.airline_id: NordwindParser,
    UralAirlinesParser.airline_id: UralAirlinesParser,
    YakutiaParser.airline_id: YakutiaParser,
}


def get_parser(airline_id: str) -> AirlineParser:
    """Instantiate the parser for ``airline_id``.

    Raises:
        ``KeyError`` if no parser is registered for the given id.
    """
    try:
        parser_cls = _PARSER_REGISTRY[airline_id]
    except KeyError as exc:
        raise KeyError(
            f"No parser registered for airline_id={airline_id!r}. "
            f"Known: {sorted(_PARSER_REGISTRY)}"
        ) from exc
    return parser_cls()


def get_all_parsers() -> list[AirlineParser]:
    """Instantiate every registered parser. Order is deterministic."""
    return [cls() for cls in _PARSER_REGISTRY.values()]


def list_registered_airlines() -> list[str]:
    """Return the sorted list of registered airline ids."""
    return sorted(_PARSER_REGISTRY)
