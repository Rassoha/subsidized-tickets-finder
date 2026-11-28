"""City lookup shared by the bot handlers.

Merges the CITY_TO_IATA maps of all registered parsers into one lookup so
users can type either the Russian city name («Калининград») or the IATA code
(«KGD») during the subscription dialog.
"""
from __future__ import annotations

import re

from app.parsers.aeroflot import CITY_TO_IATA as _AEROFLOT
from app.parsers.nordwind import CITY_TO_IATA as _NORDWIND
from app.parsers.s7 import CITY_TO_IATA as _S7
from app.parsers.ural_airlines import CITY_TO_IATA as _URAL
from app.parsers.yakutia import CITY_TO_IATA as _YAKUTIA

#: city name (as written on airline pages) → IATA code.
CITY_TO_IATA: dict[str, str] = {
    **_YAKUTIA,
    **_AEROFLOT,
    **_NORDWIND,
    **_URAL,
    **_S7,
}

#: Case-insensitive name lookup (users type «минеральные воды» too).
_LOWER_TO_IATA: dict[str, str] = {name.lower(): code for name, code in CITY_TO_IATA.items()}

#: Reverse index: IATA → canonical city name (first one wins).
IATA_TO_CITY: dict[str, str] = {}
for _name, _code in CITY_TO_IATA.items():
    IATA_TO_CITY.setdefault(_code, _name)

#: Every IATA code known to the project.
KNOWN_IATA: set[str] = set(IATA_TO_CITY)

_IATA_RE = re.compile(r"^[A-Za-z]{3}$")


def normalize_city_input(text: str | None) -> str | None:
    """Return the IATA code for a city name or an explicit IATA code.

    Case-insensitive for both forms; returns None for unknown input.
    """
    if not text:
        return None
    cleaned = " ".join(text.replace("\u00a0", " ").split())
    if not cleaned:
        return None
    upper = cleaned.upper()
    if _IATA_RE.match(upper):
        if upper in KNOWN_IATA:
            return upper
        return None
    return CITY_TO_IATA.get(cleaned) or _LOWER_TO_IATA.get(cleaned.lower())


def display_city(iata: str) -> str:
    """Human-readable city name for an IATA code («KGD (Калининград)»)."""
    name = IATA_TO_CITY.get(iata)
    return f"{iata} ({name})" if name else iata
