"""Parse tasks: one task per airline + the beat orchestrator.

Task split by transport so Playwright (Chromium) work lands on dedicated
workers:

  - ``parse_airline``          → queue ``parse.http`` (httpx parsers);
  - ``parse_browser_airline``  → queue ``parse.browser`` (Playwright parsers);
  - ``parse_all_airlines``     → beat entry, fans out the two above.

Every parse task returns a JSON-serializable diff summary and enqueues
``notify_route_changes`` for the changes it found.
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from celery import Task

from app.core.database import create_engine, create_session_factory
from app.core.playwright_client import PlaywrightFetchError
from app.parsers.base import ParserError
from app.workers.celery_app import celery_app

if TYPE_CHECKING:
    from app.services.routes_service import SyncReport

logger = logging.getLogger(__name__)

_AUTORETRY = (ParserError, PlaywrightFetchError, ConnectionError, TimeoutError)


class _SessionMixin:
    """Lazily created async engine shared by task invocations in a worker."""

    _engine = None
    _session_factory = None

    @classmethod
    def session_factory(cls):
        if cls._session_factory is None:
            cls._engine = create_engine()
            cls._session_factory = create_session_factory(cls._engine)
        return cls._session_factory


def _is_browser_parser(airline_id: str) -> bool:
    from app.parsers.playwright_base import PlaywrightAirlineParser
    from app.parsers.registry import get_parser

    return isinstance(get_parser(airline_id), PlaywrightAirlineParser)


@celery_app.task(
    name="app.workers.tasks.parse_routes.parse_all_airlines",
    bind=True,
    max_retries=2,
    autoretry_for=_AUTORETRY,
    retry_backoff=True,
)
def parse_all_airlines(self: Task) -> list[str]:
    """Beat entry: fan out one parse task per registered airline."""
    from app.parsers.registry import list_registered_airlines

    task_ids: list[str] = []
    for airline_id in list_registered_airlines():
        task = (
            parse_browser_airline
            if _is_browser_parser(airline_id)
            else parse_airline
        )
        async_result = task.apply_async(args=[airline_id])
        task_ids.append(async_result.id)
        logger.info("Scheduled parse of %s (%s)", airline_id, async_result.id)
    return task_ids


@celery_app.task(
    name="app.workers.tasks.parse_routes.parse_airline",
    bind=True,
    max_retries=3,
    autoretry_for=_AUTORETRY,
    retry_backoff=True,
    retry_backoff_max=600,
)
def parse_airline(self: Task, airline_id: str) -> dict:
    """Parse one httpx-based airline; sync + enqueue notifications."""
    return asyncio.run(_parse_and_notify(airline_id))


@celery_app.task(
    name="app.workers.tasks.parse_routes.parse_browser_airline",
    bind=True,
    max_retries=3,
    autoretry_for=_AUTORETRY,
    retry_backoff=True,
    retry_backoff_max=600,
)
def parse_browser_airline(self: Task, airline_id: str) -> dict:
    """Parse one Playwright-based airline; sync + enqueue notifications."""
    return asyncio.run(_parse_and_notify(airline_id))


async def _parse_and_notify(airline_id: str) -> dict:
    """The real pipeline, async: parse → sync → collect → dispatch.

    Split out of the Celery task bodies so the integration tests can run the
    pipeline without a broker.
    """
    from app.parsers.registry import get_parser
    from app.services import NotificationsService, RoutesService
    from app.workers.tasks.send_notifications import collect_from_report, make_sender

    parser = get_parser(airline_id)
    try:
        result = await parser.parse()
    finally:
        # Release the transport (httpx client or Chromium) right away —
        # the browser must not linger between airlines / task invocations.
        await parser.aclose()

    session_factory = _SessionMixin.session_factory()
    async with session_factory() as session:
        routes_service = RoutesService()
        report: SyncReport = await routes_service.sync_result(session, result)
        if report.has_changes:
            payload = report_to_payload(report)
            notifications = await collect_from_report(session, payload)
            sender = await make_sender()
            stats = await NotificationsService().dispatch(
                session, notifications, sender
            )
            logger.info("%s: pipeline done — %s", airline_id, stats)
        else:
            logger.info("%s: no changes since previous snapshot", airline_id)
        await session.commit()

    return report_to_payload(report)


def report_to_payload(report: SyncReport) -> dict:
    """JSON-serializable summary of a sync report for queue transport."""
    return {
        "airline_id": report.airline_id,
        "created": [
            {"route": route.model_dump(mode="json"), "db_id": db_id}
            for route, db_id in report.created
        ],
        "price_changes": [
            {
                "route": change.route.model_dump(mode="json"),
                "db_id": change.db_id,
                "old_price_rub": change.old_price_rub,
                "new_price_rub": change.new_price_rub,
            }
            for change in report.price_changes
        ],
        "disappeared": [
            {"route": route.model_dump(mode="json"), "db_id": db_id}
            for route, db_id in report.disappeared
        ],
        "unchanged_count": report.unchanged_count,
        "total_in_snapshot": report.total_in_snapshot,
    }
