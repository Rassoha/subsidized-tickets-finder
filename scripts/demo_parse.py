"""Demo script: run all parsers on the bundled HTML fixtures.

This script does not touch the network — it loads the HTML fixtures
shipped in tests/fixtures/ and runs every parser on them. Useful to verify
the project works end-to-end after installation, without depending on the
airline websites being reachable.

Usage:
    cd <project root>
    PYTHONPATH=. python scripts/demo_parse.py
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.parsers import NordwindParser, UralAirlinesParser, YakutiaParser
from app.parsers.base import AirlineParser

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


async def run_one(parser: AirlineParser, fixture_name: str) -> None:
    html = (FIXTURES / fixture_name).read_text(encoding="utf-8")
    # Each parser exposes its internal _extract_routes for testing — we
    # call it directly to bypass the HTTP fetch. Nordwind needs the year arg,
    # others don't — use try/except to handle both signatures cleanly.
    try:
        routes = parser._extract_routes(html, year=2026)
    except TypeError:
        routes = parser._extract_routes(html)
    info = parser.airline_info()
    print(f"\n=== {info.name} ({info.iata}) ===")
    print(f"Total routes: {len(routes)}")
    # Group by program for readability
    by_program: dict[str, int] = {}
    for r in routes:
        by_program[r.program.value] = by_program.get(r.program.value, 0) + 1
    for program, count in sorted(by_program.items()):
        print(f"  {program:35s}  {count} routes")
    # Show first 3 routes as samples
    print("  Sample routes:")
    for r in routes[:3]:
        transfer_info = f" (transfer via {', '.join(r.transfer_via)})" if r.transfer else ""
        print(
            f"    {r.origin_iata}->{r.destination_iata}  "
            f"{r.max_price_rub:>6}rub  {r.program.value}{transfer_info}"
        )


async def main() -> None:
    print("Running all parsers on bundled HTML fixtures...")
    print(f"Fixtures directory: {FIXTURES}")

    await run_one(NordwindParser(), "nordwind_subsidies.html")
    await run_one(YakutiaParser(), "yakutia_subsidies.html")
    await run_one(UralAirlinesParser(), "uralairlines_subsidies.html")

    print("\nAll parsers ran successfully.")


if __name__ == "__main__":
    asyncio.run(main())
