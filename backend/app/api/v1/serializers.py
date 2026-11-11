"""ORM to API model conversion."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import models as m
from app.schemas.api import AgentOut, ArtifactOut, MessageOut, RunOut, TaskOut


def run_out(db: Session, run: m.Workflow) -> RunOut:
    out = RunOut.model_validate(run)
    out.project_name = db.scalar(select(m.Project.name).where(m.Project.id == run.project_id))
    rows = db.execute(
        select(m.Task.status, func.count()).where(m.Task.workflow_id == run.id).group_by(m.Task.status)
    ).all()
    out.task_counts = {status: count for status, count in rows}
    return out


def task_out(task: m.Task, agents: dict[Any, str]) -> TaskOut:
    out = TaskOut.model_validate(task)
    out.assigned_agent = agents.get(task.assigned_agent_id)
    out.depends_on = sorted(d.key for d in task.dependencies)
    return out


def message_out(message: m.AgentMessage, agents: dict[Any, str], tasks: dict[Any, str]) -> MessageOut:
    return MessageOut(
        id=message.id,
        type=message.type,
        sender=agents.get(message.sender_id, "system"),
        recipient=agents.get(message.recipient_id, "all"),
        task=tasks.get(message.task_id),
        payload=message.payload,
        created_at=message.created_at,
    )


def agent_out(instance: m.AgentInstance, tasks: list[m.Task], executions: list[m.AgentExecution]) -> AgentOut:
    definition = instance.definition
    mine = [t for t in tasks if t.assigned_agent_id == instance.id]
    runs = [e for e in executions if e.agent_instance_id == instance.id and e.attempt > 0]
    done = [e for e in runs if e.status == "succeeded"]
    current = next((t.key for t in mine if t.status == "running"), None)
    return AgentOut(
        id=instance.id,
        name=instance.name,
        role=definition.role,
        objective=definition.objective,
        status="busy" if current else ("idle" if instance.status != "retired" else "retired"),
        depth=instance.depth,
        parent_id=instance.parent_instance_id,
        is_dynamic=definition.is_dynamic,
        spawn_reason=instance.spawn_reason,
        capabilities=definition.capabilities,
        allowed_tools=definition.allowed_tools,
        model_tier=definition.model_tier,
        parameters=definition.parameters,
        budget=definition.budget,
        evaluation_criterion=definition.evaluation_criterion,
        current_task=current,
        tasks=[{"key": t.key, "title": t.title, "status": t.status, "category": t.category} for t in mine],
        stats={
            "executions": len(runs),
            "succeeded": len(done),
            "failed": len([e for e in runs if e.status == "failed"]),
            "llm_calls": sum(e.llm_calls for e in runs),
            "tokens": sum(e.input_tokens + e.output_tokens for e in runs),
            "tool_calls": sum(e.tool_calls for e in runs),
            "sandbox_seconds": round(sum(e.sandbox_seconds for e in runs), 2),
            "cost_usd": sum(e.cost_usd for e in runs),
            "mean_latency_ms": (sum(e.latency_ms for e in done) / len(done)) if done else None,
        },
        created_at=instance.created_at,
    )


def generated_artifact_out(artifact: m.GeneratedArtifact) -> ArtifactOut:
    return ArtifactOut(
        id=artifact.id,
        name=artifact.name,
        kind=artifact.kind,
        media_type=artifact.media_type,
        size_bytes=artifact.size_bytes,
        sha256=artifact.sha256,
        meta=artifact.meta,
        created_at=artifact.created_at,
        source="generated",
        download_url=f"/api/v1/artifacts/generated/{artifact.id}/download",
    )


_MEDIA = {"code": "text/x-python", "config": "application/json", "metrics": "application/json",
          "environment": "application/json", "log": "text/plain", "predictions": "text/csv"}  # fmt: skip


def experiment_artifact_out(artifact: m.ExperimentArtifact, experiment_key: str) -> ArtifactOut:
    return ArtifactOut(
        id=artifact.id,
        name=artifact.name,
        kind=artifact.kind,
        media_type=_MEDIA.get(artifact.kind, "application/octet-stream"),
        size_bytes=artifact.size_bytes,
        sha256=artifact.sha256,
        meta={},
        created_at=artifact.created_at,
        source="experiment",
        run_id=artifact.run_id,
        experiment_key=experiment_key,
        download_url=f"/api/v1/artifacts/experiment/{artifact.id}/download",
    )
