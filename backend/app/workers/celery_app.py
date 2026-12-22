"""Celery app проекта: брокер Redis, расписание общего сбора (ITD-84)."""

from __future__ import annotations

from typing import Any

from celery import Celery

from app.core.config import Settings, get_settings

SCHEDULED_TASK_NAME = "pipeline.run_scheduled"
SCHEDULED_TASK_KEY = "shared-pipeline"
COMMENTS_REFRESH_TASK_NAME = "comments.refresh_staged"
COMMENTS_REFRESH_TASK_KEY = "comments-refresh-staged"
COMMENTS_REFRESH_INTERVAL_SECONDS = 900.0
GUEST_CLEANUP_TASK_NAME = "guests.cleanup_expired"
GUEST_CLEANUP_TASK_KEY = "guests-cleanup-expired"


def build_beat_schedule(settings: Settings | None = None) -> dict[str, dict[str, Any]]:
    """Расписание Beat: общий сбор, комментарии и независимая очистка истёкших гостей."""
    conf = settings if settings is not None else get_settings()
    schedule: dict[str, dict[str, Any]] = {}
    if conf.scheduled_pipeline_enabled:
        schedule[SCHEDULED_TASK_KEY] = {
            "task": SCHEDULED_TASK_NAME,
            "schedule": float(conf.scheduled_pipeline_interval_seconds),
        }
        schedule[COMMENTS_REFRESH_TASK_KEY] = {
            "task": COMMENTS_REFRESH_TASK_NAME,
            "schedule": COMMENTS_REFRESH_INTERVAL_SECONDS,
        }
    if conf.guest_cleanup_enabled:
        schedule[GUEST_CLEANUP_TASK_KEY] = {
            "task": GUEST_CLEANUP_TASK_NAME,
            "schedule": float(conf.guest_cleanup_interval_seconds),
        }
    return schedule


celery_app = Celery(
    "upivo",
    broker=get_settings().redis_url.get_secret_value(),
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    beat_schedule=build_beat_schedule(),
    broker_connection_retry_on_startup=True,
)
