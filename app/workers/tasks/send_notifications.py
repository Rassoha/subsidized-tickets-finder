"""Notification task: match route changes to subscriptions and deliver.

Runs on the ``notify`` queue with a rate limit that keeps us under
Telegram's 30 msg/s budget. The Telegram sender is injected (``make_sender``)
so tests can replace it with a fake.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC

from app.core.config import settings
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


async def make_sender():
    """Return the production Telegram sender (aiogram Bot per message).

    Created per dispatch batch: notifications are rare (tens per day), so
    the connection setup cost is irrelevant next to simplicity and
    robustness. Returns an async no-op sender when the bot token is not
    configured — the pipeline keeps running, deliveries are journaled as
    ``failed``.
    """
    if settings.telegram_bot_token == "CHANGE_ME" or not settings.telegram_bot_token:
        logger.warning("TELEGRAM_BOT_TOKEN is not configured — notifications fail")

        async def _no_sender(telegram_id: int, text: str) -> bool:
            return False

        return _no_sender

    from app.bot.telegram_sender import send_telegram_message

    return send_telegram_message


def payload_to_report(payload: dict):
    """Rebuild a SyncReport from the JSON payload produced by parse tasks."""
    from app.models.domain import SubsidizedRoute
    from app.services.routes_service import PriceChange, SyncReport

    return SyncReport(
        airline_id=payload["airline_id"],
        fetched_at=None,
        created=[
            (SubsidizedRoute.model_validate(item["route"]), item["db_id"])
            for item in payload.get("created", [])
        ],
        price_changes=[
            PriceChange(
                route=SubsidizedRoute.model_validate(item["route"]),
                db_id=item["db_id"],
                old_price_rub=item["old_price_rub"],
                new_price_rub=item["new_price_rub"],
            )
            for item in payload.get("price_changes", [])
        ],
        disappeared=[
            (SubsidizedRoute.model_validate(item["route"]), item["db_id"])
            for item in payload.get("disappeared", [])
        ],
        unchanged_count=payload.get("unchanged_count", 0),
        total_in_snapshot=payload.get("total_in_snapshot", 0),
    )


async def collect_from_report(session, payload: dict) -> list:
    """Rebuild the report and run the matcher inside ``session``."""
    from app.services import NotificationsService

    report = payload_to_report(payload)
    if report.fetched_at is None:
        from datetime import datetime

        report.fetched_at = datetime.now(UTC)
    return await NotificationsService().collect_from_sync(session, report)


@celery_app.task(
    name="app.workers.tasks.send_notifications.notify_route_changes",
    bind=True,
    max_retries=3,
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    rate_limit="25/m",
)
def notify_route_changes(self, payload: dict) -> dict:
    """Deliver notifications for one airline's route diff."""
    return asyncio.run(_notify_impl(payload))


async def _notify_impl(payload: dict) -> dict:
    from app.services import NotificationsService
    from app.workers.tasks.parse_routes import _SessionMixin

    session_factory = _SessionMixin.session_factory()
    async with session_factory() as session:
        notifications = await collect_from_report(session, payload)
        sender = await make_sender()
        stats = await NotificationsService().dispatch(session, notifications, sender)
        await session.commit()
    return {"sent": stats.sent, "failed": stats.failed, "dedup_skipped": stats.dedup_skipped}
