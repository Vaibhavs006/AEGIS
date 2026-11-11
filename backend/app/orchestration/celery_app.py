"""Celery application. Used when AEGIS_EXECUTION_MODE=celery."""

from __future__ import annotations

import uuid

from celery import Celery

from app.config import get_settings

settings = get_settings()
celery_app = Celery("aegis", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    task_time_limit=settings.limits.max_runtime_s + 300,
    broker_connection_retry_on_startup=True,
)


@celery_app.task(name="aegis.run_workflow")
def run_workflow_task(workflow_id: str) -> str:
    from app.logging import configure_logging
    from app.orchestration.workflow import run_workflow

    configure_logging()
    return run_workflow(uuid.UUID(workflow_id))
