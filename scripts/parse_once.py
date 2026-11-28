"""One-shot parse cycle for a local (no-Docker) run.

Executes the exact same pipeline as the Celery worker
(parse → sync to DB → match subscriptions → dispatch notifications)
for every registered airline, sequentially, and prints a summary.

Usage (from the project root):
    .venv/Scripts/python scripts/parse_once.py
"""
from __future__ import annotations

import asyncio
import io
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from app.parsers.registry import list_registered_airlines  # noqa: E402
from app.workers.tasks.parse_routes import _parse_and_notify  # noqa: E402


async def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    failures: list[str] = []
    started = time.monotonic()

    for airline_id in list_registered_airlines():
        print(f"--- {airline_id}: parsing…", flush=True)
        try:
            payload = await _parse_and_notify(airline_id)
        except Exception as exc:  # noqa: BLE001 — one site failing must not stop the rest
            print(f"    FAILED: {type(exc).__name__}: {exc}", flush=True)
            failures.append(airline_id)
            continue
        print(
            f"    snapshot={payload['total_in_snapshot']}"
            f"  new={len(payload['created'])}"
            f"  price_changes={len(payload['price_changes'])}"
            f"  disappeared={len(payload['disappeared'])}"
            f"  unchanged={payload['unchanged_count']}",
            flush=True,
        )

    elapsed = time.monotonic() - started
    print(f"\nDone in {elapsed:.0f}s. Failures: {failures or 'none'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
