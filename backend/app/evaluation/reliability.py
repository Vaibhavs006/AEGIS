"""Agent reliability from recorded outcomes.

Empirical reliability (what happened) is kept apart from model-reported confidence.
Calibration statistics are only produced when enough labelled outcomes exist.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import models as m
from app.evaluation.metrics import calibration_summary
from app.schemas.enums import ExecutionStatus


def agent_reliability(session: Session, agent_name: str | None = None) -> list[dict[str, Any]]:
    """Per-agent-definition statistics across all recorded executions."""
    rows = session.execute(
        select(m.AgentExecution, m.AgentDefinition.name, m.Task)
        .join(m.AgentInstance, m.AgentInstance.id == m.AgentExecution.agent_instance_id)
        .join(m.AgentDefinition, m.AgentDefinition.id == m.AgentInstance.definition_id)
        .join(m.Task, m.Task.id == m.AgentExecution.task_id)
        .where(m.AgentExecution.attempt > 0)
    ).all()
    grouped: dict[str, list[tuple[m.AgentExecution, m.Task]]] = {}
    for execution, name, task in rows:
        if agent_name is None or name == agent_name:
            grouped.setdefault(name, []).append((execution, task))
    feedback: dict[str, list[m.RoutingFeedback]] = {}
    for item in session.scalars(select(m.RoutingFeedback)):
        feedback.setdefault(item.agent_name, []).append(item)
    out = []
    for name in sorted(grouped):
        pairs = grouped[name]
        executions = [e for e, _ in pairs]
        finished = [e for e in executions if e.status != ExecutionStatus.RUNNING]
        succeeded = [e for e in finished if e.status == ExecutionStatus.SUCCEEDED]
        invalid = [e for e in finished if e.output_valid is False]
        # Calibration: confidence stated by the agent vs correctness from ground truth.
        labelled = [
            (e.confidence, bool(t.evaluation.get("correct")))
            for e, t in pairs
            if e.confidence is not None and t.evaluation and "correct" in t.evaluation
        ]
        history = feedback.get(name, [])
        rejected = [f for f in history if f.components.get("reviewer_rejected")]
        latencies = [e.latency_ms for e in succeeded]
        out.append(
            {
                "agent": name,
                "executions": len(finished),
                "completion_rate": len(succeeded) / len(finished) if finished else None,
                "validation_error_rate": len(invalid) / len(finished) if finished else None,
                "reviewer_rejection_rate": len(rejected) / len(history) if history else None,
                "mean_quality": float(np.mean([f.components.get("quality_used", 0.0) for f in history]))
                if history
                else None,
                "mean_reward": float(np.mean([f.reward for f in history])) if history else None,
                "mean_latency_ms": float(np.mean(latencies)) if latencies else None,
                "p95_latency_ms": float(np.percentile(latencies, 95)) if latencies else None,
                "total_cost_usd": float(sum(e.cost_usd for e in finished)),
                "sandbox_seconds": float(sum(e.sandbox_seconds for e in finished)),
                "calibration": calibration_summary([c for c, _ in labelled], [ok for _, ok in labelled]),
                "verified_outcomes": len(history),
            }
        )
    return out
