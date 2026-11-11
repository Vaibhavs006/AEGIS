"""Typed tool registry with permission checks.

Agents reach every side-effecting capability through `ToolRegistry.call`. A call is
allowed only if the tool is listed in the agent definition's `allowed_tools`; inputs are
validated against the tool's Pydantic model; every decision is written to the audit log.
Agents hold no reference to the handlers and cannot change their own permissions.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.coordination.bus import audit
from app.database import models as m
from app.schemas.enums import ApprovalStatus


class ToolPermissionError(PermissionError):
    pass


class ApprovalPending(RuntimeError):
    """The call needs human approval; the task is blocked until it is decided."""


@dataclass(frozen=True)
class ToolContext:
    session: Session
    workflow: m.Workflow
    task: m.Task
    instance: m.AgentInstance


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[ToolContext, Any], Any]
    requires_approval: bool = False
    external: bool = False


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"tool '{spec.name}' already registered")
        self._tools[spec.name] = spec

    def names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "requires_approval": t.requires_approval,
                "external": t.external,
                "input_schema": t.input_model.model_json_schema(),
            }
            for t in self._tools.values()
        ]

    def call(self, ctx: ToolContext, name: str, /, **kwargs: Any) -> Any:
        definition = ctx.instance.definition

        def record(allowed: bool, reason: str | None = None) -> None:
            audit(
                ctx.session,
                actor=ctx.instance.name,
                action=f"tool.{name}",
                allowed=allowed,
                workflow_id=ctx.workflow.id,
                detail={"task": ctx.task.key, **({"reason": reason} if reason else {})},
            )

        spec = self._tools.get(name)
        if spec is None:
            record(False, "unknown tool")
            raise ToolPermissionError(f"unknown tool '{name}'")
        if name not in definition.allowed_tools:
            record(False, "not in allowed_tools")
            raise ToolPermissionError(f"agent '{ctx.instance.name}' may not use tool '{name}'")
        try:
            payload = spec.input_model.model_validate(kwargs)
        except ValidationError as exc:
            record(False, "invalid input")
            raise ValueError(f"invalid input for tool '{name}': {exc}") from exc
        if spec.requires_approval:
            approval = ctx.session.scalar(
                select(m.ApprovalRequest).where(
                    m.ApprovalRequest.task_id == ctx.task.id, m.ApprovalRequest.action == name
                )
            )
            if approval is None:
                ctx.session.add(
                    m.ApprovalRequest(
                        workflow_id=ctx.workflow.id,
                        task_id=ctx.task.id,
                        action=name,
                        reason=f"{ctx.instance.name} requested an action that needs approval",
                        payload=payload.model_dump(mode="json"),
                    )
                )
                record(False, "approval requested")
                ctx.session.commit()
                raise ApprovalPending(name)
            if approval.status == ApprovalStatus.PENDING:
                raise ApprovalPending(name)
            if approval.status == ApprovalStatus.DENIED:
                record(False, "approval denied")
                raise ToolPermissionError(f"approval for '{name}' was denied")
        record(True)
        return spec.handler(ctx, payload)
