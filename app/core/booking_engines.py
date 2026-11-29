"""Booking-engine registry: which airline's ticket calendar is reachable.

Each engine is an airline's real booking system. Supported today (verified
live):

  - Nordwind  — Nemo GraphQL on n4.websky.aero;
  - «Якутия»  — Nemo GraphQL on r3.websky.aero;
  - Уральские — Nemo WX JSON on booking.uralairlines.ru (integration in
    progress; listed as unavailable until the calendar lands).

S7 and Аэрофлот run custom engines without a discovered price-calendar
endpoint — their engines are not integrated.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.nemo_client import NemoClient


@dataclass(frozen=True, slots=True)
class EngineConfig:
    """One airline's booking engine reachable from the project."""

    airline_id: str
    airline_name: str
    api_url: str
    origin_site: str
    #: engine kind — clients dispatch on this
    kind: str = "nemo-graphql"


#: Engines wired into /tickets today.
ENGINES: list[EngineConfig] = [
    EngineConfig(
        airline_id="nordwind",
        airline_name="Nordwind",
        api_url="https://n4.websky.aero/graphql/query/nemo",
        origin_site="https://nordwindairlines.ru",
    ),
    EngineConfig(
        airline_id="yakutia",
        airline_name="«Якутия»",
        api_url="https://r3.websky.aero/graphql/query/nemo",
        origin_site="https://www.yakutia.aero",
    ),
]


def nemo_clients() -> list[tuple[EngineConfig, NemoClient]]:
    """Instantiate one client per configured Nemo engine."""
    return [
        (config, NemoClient(api_url=config.api_url, origin_site=config.origin_site))
        for config in ENGINES
        if config.kind == "nemo-graphql"
    ]
