"""Celery application: beat schedule, queues and task routing.

Three queues (see docs/scaling.md):

  - ``parse.http``    — cheap parsers (httpx), scale freely;
  - ``parse.browser`` — Playwright parsers, limited concurrency (Chromium);
  - ``notify``        — Telegram delivery with a global rate limit.

Beat runs ``parse_all_airlines`` every ``PARSER_INTERVAL_MIN`` minutes; it
fans out one ``parse_airline`` task per registered airline onto the right
queue. Each parse task syncs the snapshot to PostgreSQL and enqueues
``notify_route_changes`` for the diff.

Running the worker locally (Windows needs the solo pool):

    celery -A app.workers.celery_app.celery_app worker --pool=solo \
        -Q parse.http,parse.browser,notify -l INFO
    celery -A app.workers.celery_app.celery_app beat -l INFO
"""
from __future__ import annotations

from celery import Celery
from kombu import Queue

from app.core.config import settings

celery_app = Celery(
    "aviasubsidy",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "app.workers.tasks.parse_routes",
        "app.workers.tasks.send_notifications",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Europe/Moscow",
    enable_utc=True,
    # Fair delivery of long parsing tasks.
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    worker_max_tasks_per_child=20,  # recycle: Chromium leaks over long runs
    task_default_queue="parse.http",
    task_queues=(
        Queue("parse.http"),
        Queue("parse.browser"),
        Queue("notify"),
    ),
    task_routes={
        "app.workers.tasks.parse_routes.parse_airline": {"queue": "parse.http"},
        "app.workers.tasks.parse_routes.parse_browser_airline": {
            "queue": "parse.browser"
        },
        "app.workers.tasks.send_notifications.notify_route_changes": {
            "queue": "notify"
        },
        "app.workers.tasks.parse_routes.parse_all_airlines": {"queue": "parse.http"},
    },
    beat_schedule={
        "parse-all-airlines": {
            "task": "app.workers.tasks.parse_routes.parse_all_airlines",
            "schedule": settings.parser_interval_min * 60,
        },
    },
)
