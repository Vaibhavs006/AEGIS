"""Launching workflows: a background thread (inline mode) or a Celery worker."""

from __future__ import annotations

import threading
import uuid

import structlog

from app.config import get_settings

log = structlog.get_logger(__name__)
_active: dict[uuid.UUID, threading.Thread] = {}
_lock = threading.Lock()


def _run(workflow_id: uuid.UUID) -> None:
    from app.orchestration.workflow import run_workflow

    try:
        run_workflow(workflow_id)
    except Exception:
        log.error("workflow.thread_failed", workflow_id=str(workflow_id))
    finally:
        with _lock:
            _active.pop(workflow_id, None)


def launch(workflow_id: uuid.UUID) -> str:
    """Start or resume a workflow. Returns the execution mode used."""
    mode = get_settings().execution_mode
    if mode == "celery":
        from app.orchestration.celery_app import run_workflow_task

        run_workflow_task.delay(str(workflow_id))
        return "celery"
    with _lock:
        thread = _active.get(workflow_id)
        if thread is not None and thread.is_alive():
            return "inline (already running)"
        thread = threading.Thread(target=_run, args=(workflow_id,), name=f"aegis-wf-{workflow_id}", daemon=True)
        _active[workflow_id] = thread
        thread.start()
    return "inline"


def is_active(workflow_id: uuid.UUID) -> bool:
    with _lock:
        thread = _active.get(workflow_id)
        return thread is not None and thread.is_alive()
