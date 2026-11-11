"""Typed inter-agent messages and the workflow event log."""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.database import models as m
from app.schemas.enums import MessageType

_lock = threading.Lock()
_last_seq = 0


def next_seq() -> int:
    """Strictly increasing microsecond timestamp. Unique within a process."""
    global _last_seq
    with _lock:
        _last_seq = max(_last_seq + 1, time.time_ns() // 1000)
        return _last_seq


def emit(session: Session, workflow_id: uuid.UUID, type_: str, payload: dict[str, Any]) -> None:
    session.add(m.WorkflowEvent(workflow_id=workflow_id, seq=next_seq(), type=type_, payload=payload))


def send(
    session: Session,
    workflow_id: uuid.UUID,
    type_: MessageType,
    *,
    sender: m.AgentInstance | None,
    recipient: m.AgentInstance | None,
    task: m.Task | None = None,
    payload: dict[str, Any] | None = None,
) -> m.AgentMessage:
    """Persist a typed message and mirror it to the event log for live views."""
    message = m.AgentMessage(
        workflow_id=workflow_id,
        type=type_,
        sender_id=sender.id if sender else None,
        recipient_id=recipient.id if recipient else None,
        task_id=task.id if task else None,
        payload=payload or {},
    )
    session.add(message)
    emit(
        session,
        workflow_id,
        "agent.message",
        {
            "type": type_.value,
            "from": sender.name if sender else "system",
            "to": recipient.name if recipient else "all",
            "task": task.key if task else None,
            "payload": payload or {},
        },
    )
    return message


def audit(
    session: Session,
    *,
    actor: str,
    action: str,
    allowed: bool,
    workflow_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    session.add(m.AuditLog(workflow_id=workflow_id, actor=actor, action=action, allowed=allowed, detail=detail or {}))
