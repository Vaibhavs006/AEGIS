"""Explicit task state machine."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.coordination.bus import emit
from app.database import models as m
from app.database.base import utcnow
from app.schemas.enums import TERMINAL_TASK_STATES
from app.schemas.enums import TaskStatus as S

ALLOWED: dict[S, set[S]] = {
    S.QUEUED: {S.RUNNING, S.BLOCKED, S.CANCELLED},
    S.RUNNING: {S.SUCCEEDED, S.FAILED, S.RETRYING, S.BLOCKED, S.CANCELLED},
    S.RETRYING: {S.RUNNING, S.FAILED, S.CANCELLED},
    S.BLOCKED: {S.QUEUED, S.CANCELLED, S.FAILED},
    S.SUCCEEDED: set(),
    S.FAILED: set(),
    S.CANCELLED: set(),
}


class InvalidTransition(ValueError):
    pass


def transition(session: Session, task: m.Task, new: S, *, reason: str | None = None) -> None:
    current = S(task.status)
    if new not in ALLOWED[current]:
        raise InvalidTransition(f"task '{task.key}': {current.value} -> {new.value} is not allowed")
    task.status = new
    if new == S.RUNNING and task.started_at is None:
        task.started_at = utcnow()
    if new in TERMINAL_TASK_STATES:
        task.finished_at = utcnow()
    if new in (S.FAILED, S.BLOCKED) and reason:
        task.error = reason
    emit(
        session,
        task.workflow_id,
        "task.status",
        {
            "task_id": str(task.id),
            "key": task.key,
            "from": current.value,
            "to": new.value,
            "retry_count": task.retry_count,
            "reason": reason,
        },
    )
