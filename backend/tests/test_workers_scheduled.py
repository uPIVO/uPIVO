"""Celery-задача общего запуска: регистрация, расписание, безопасный AI.

Beat и Worker не поднимаются: проверяется постановка расписания, регистрация
задачи рядом с relevance-задачами и компактный сериализуемый результат.
Реальная передача через Redis/PostgreSQL проверяется Compose-прогоном.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.pipeline.analysis import AnalysisStats
from app.pipeline.lock import PipelineLockBusy
from app.pipeline.run import SharedPipelineResult
from app.processing.normalize import NormalizeStats
from app.services.source_sync import SourceSyncResult
from app.workers import tasks
from app.workers.celery_app import (
    GUEST_CLEANUP_TASK_KEY,
    GUEST_CLEANUP_TASK_NAME,
    SCHEDULED_TASK_NAME,
    build_beat_schedule,
    celery_app,
)


def _settings(**overrides) -> Settings:
    values = {
        "scheduled_pipeline_enabled": True,
        "scheduled_pipeline_interval_seconds": 1800,
        "scheduled_paid_ai_enabled": True,
    }
    values.update(overrides)
    return Settings(**values)


def test_source_limit_accepts_positive_and_none():
    """Лимит на источник опционален: None — обычное production-поведение."""
    assert Settings(scheduled_pipeline_source_limit=None).scheduled_pipeline_source_limit is None
    assert Settings().scheduled_pipeline_source_limit is None
    assert Settings(scheduled_pipeline_source_limit=10).scheduled_pipeline_source_limit == 10
    assert Settings(scheduled_pipeline_source_limit=1).scheduled_pipeline_source_limit == 1


@pytest.mark.parametrize("value", [0, -1, -10])
def test_source_limit_rejects_non_positive(value):
    with pytest.raises(ValidationError):
        Settings(scheduled_pipeline_source_limit=value)


def _result(**overrides) -> SharedPipelineResult:
    values = {
        "run_id": "run123",
        "trigger": "schedule",
        "sync": (SourceSyncResult(10, "youtube", "collected", fetched=2, saved=2),),
        "normalize": NormalizeStats(processed=2, failed=0, skipped=0),
        "clusters": [],
        "unclustered": 2,
        "analysis": AnalysisStats(selected=2, succeeded=2, queue_succeeded=2),
        "analysis_skip_reason": None,
        "duration_seconds": 1.23456,
    }
    values.update(overrides)
    return SharedPipelineResult(**values)


def test_schedule_defaults_are_off_with_paid_ai_on():
    defaults = Settings()
    # Расписание — явный переключатель запуска, полный auto AI разрешён.
    assert defaults.scheduled_pipeline_enabled is False
    assert defaults.scheduled_paid_ai_enabled is True
    assert defaults.scheduled_pipeline_interval_seconds == 1800
    assert defaults.guest_cleanup_enabled is True
    assert defaults.guest_cleanup_interval_seconds == 3600

    default_schedule = build_beat_schedule(Settings(scheduled_pipeline_enabled=False))
    assert "shared-pipeline" not in default_schedule
    assert "comments-refresh-staged" not in default_schedule
    assert default_schedule == {
        GUEST_CLEANUP_TASK_KEY: {
            "task": GUEST_CLEANUP_TASK_NAME,
            "schedule": 3600.0,
        },
    }
    assert (
        build_beat_schedule(
            Settings(scheduled_pipeline_enabled=False, guest_cleanup_enabled=False)
        )
        == {}
    )
    assert celery_app.conf.beat_schedule == build_beat_schedule()


def test_beat_schedule_uses_configured_interval_in_utc():
    schedule = build_beat_schedule(_settings())
    assert schedule == {
        "shared-pipeline": {
            "task": SCHEDULED_TASK_NAME,
            "schedule": 1800.0,
        },
        "comments-refresh-staged": {
            "task": "comments.refresh_staged",
            "schedule": 900.0,
        },
        GUEST_CLEANUP_TASK_KEY: {
            "task": GUEST_CLEANUP_TASK_NAME,
            "schedule": 3600.0,
        },
    }
    without_cleanup = build_beat_schedule(_settings(guest_cleanup_enabled=False))
    assert GUEST_CLEANUP_TASK_KEY not in without_cleanup
    assert "shared-pipeline" in without_cleanup
    assert "comments-refresh-staged" in without_cleanup
    assert build_beat_schedule(_settings(scheduled_pipeline_interval_seconds=120))[
        "shared-pipeline"
    ]["schedule"] == 120.0
    assert celery_app.conf.timezone == "UTC"
    assert celery_app.conf.enable_utc is True


def test_scheduled_task_is_registered_next_to_relevance_tasks():
    assert SCHEDULED_TASK_NAME in celery_app.tasks
    for name in (
        "relevance.score_user_content_unit",
        "relevance.score_content_unit_for_eligible_users",
        "relevance.recalculate_user",
        "relevance.recalculate_user_source",
    ):
        assert name in celery_app.tasks


def test_task_skips_when_schedule_disabled(monkeypatch):
    called: list[dict] = []

    async def fake_run(**kwargs):
        called.append(kwargs)
        return _result()

    monkeypatch.setattr(tasks, "run_shared_pipeline", fake_run)
    monkeypatch.setattr(tasks, "get_settings", lambda: _settings(scheduled_pipeline_enabled=False))

    assert tasks.run_scheduled_pipeline_task() == {
        "status": "skipped_disabled",
        "trigger": "schedule",
    }
    assert called == []


def test_task_returns_skipped_locked_without_running_stages(monkeypatch):
    async def fake_run(**kwargs):
        raise PipelineLockBusy("skipped_locked")

    monkeypatch.setattr(tasks, "run_shared_pipeline", fake_run)
    monkeypatch.setattr(tasks, "get_settings", lambda: _settings())

    assert tasks.run_scheduled_pipeline_task() == {
        "status": "skipped_locked",
        "trigger": "schedule",
    }


def test_task_runs_shared_pipeline_once_and_returns_json(monkeypatch):
    calls: list[dict] = []

    async def fake_run(**kwargs):
        calls.append(kwargs)
        return _result()

    monkeypatch.setattr(tasks, "run_shared_pipeline", fake_run)
    monkeypatch.setattr(tasks, "get_settings", lambda: _settings())

    payload = tasks.run_scheduled_pipeline_task()

    # По умолчанию флаг платного AI включён, лимит на источник не задан.
    assert calls == [{"trigger": "schedule", "allow_paid_ai": True, "limit": None}]
    encoded = json.dumps(payload)
    assert len(encoded) < 2000
    assert payload["status"] == "completed"
    assert payload["sources"]["collected"] == 1
    assert payload["ai"]["selected"] == 2
    assert payload["ai"]["queue_succeeded"] == 2
    assert payload["ai_skipped_reason"] is None
    assert payload["duration_seconds"] == 1.235


def test_task_forwards_paid_ai_opt_out(monkeypatch):
    calls: list[dict] = []

    async def fake_run(**kwargs):
        calls.append(kwargs)
        return _result(analysis=None, analysis_skip_reason="paid_ai_disabled")

    monkeypatch.setattr(tasks, "run_shared_pipeline", fake_run)
    monkeypatch.setattr(
        tasks, "get_settings", lambda: _settings(scheduled_paid_ai_enabled=False)
    )

    payload = tasks.run_scheduled_pipeline_task()

    assert calls == [{"trigger": "schedule", "allow_paid_ai": False, "limit": None}]
    assert payload["ai"] is None
    assert payload["ai_skipped_reason"] == "paid_ai_disabled"


def test_task_forwards_source_limit(monkeypatch):
    """Настроенный per-source лимит доходит до run_shared_pipeline как limit."""
    calls: list[dict] = []

    async def fake_run(**kwargs):
        calls.append(kwargs)
        return _result()

    monkeypatch.setattr(tasks, "run_shared_pipeline", fake_run)
    monkeypatch.setattr(
        tasks, "get_settings", lambda: _settings(scheduled_pipeline_source_limit=10)
    )

    tasks.run_scheduled_pipeline_task()

    assert calls == [{"trigger": "schedule", "allow_paid_ai": True, "limit": 10}]


def test_task_wrapper_is_synchronous_and_uses_asyncio_run(monkeypatch):
    async def fake_run(**kwargs):
        await asyncio.sleep(0)
        return _result()

    monkeypatch.setattr(tasks, "run_shared_pipeline", fake_run)
    monkeypatch.setattr(tasks, "get_settings", lambda: _settings())

    assert not asyncio.iscoroutinefunction(tasks.run_scheduled_pipeline_task)
    assert tasks.run_scheduled_pipeline_task()["run_id"] == "run123"
