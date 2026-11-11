"""Workflow finalisation: verified routing feedback, policy update, summaries."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.coordination import bus
from app.database import models as m
from app.evaluation import anomaly
from app.routing import router
from app.routing.reward import DEFAULT_COST_REF, Outcome
from app.schemas.contracts import ReviewReport
from app.schemas.enums import ExecutionStatus, TaskStatus
from app.schemas.enums import TaskCategory as C

# Quality multipliers applied when the adversarial review contradicts a task's output.
PENALTY_MISSED_LEAK = 0.2
PENALTY_UNSUPPORTED_CLAIM = 0.5


def usage_summary(session: Session, workflow: m.Workflow) -> dict[str, Any]:
    row = session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(m.AgentExecution.llm_calls), 0),
            func.coalesce(func.sum(m.AgentExecution.input_tokens), 0),
            func.coalesce(func.sum(m.AgentExecution.output_tokens), 0),
            func.coalesce(func.sum(m.AgentExecution.cost_usd), 0.0),
            func.coalesce(func.sum(m.AgentExecution.sandbox_seconds), 0.0),
            func.coalesce(func.sum(m.AgentExecution.tool_calls), 0),
        ).where(m.AgentExecution.workflow_id == workflow.id)
    ).one()
    messages = session.scalar(
        select(func.count()).select_from(m.AgentMessage).where(m.AgentMessage.workflow_id == workflow.id)
    )
    wall = (
        (workflow.finished_at - workflow.started_at).total_seconds()
        if workflow.started_at and workflow.finished_at
        else None
    )
    return {
        "agent_executions": int(row[0]),
        "llm_calls": int(row[1]),
        "input_tokens": int(row[2]),
        "output_tokens": int(row[3]),
        "cost_usd": float(row[4]),
        "sandbox_seconds": float(row[5]),
        "tool_calls": int(row[6]),
        "messages": int(messages or 0),
        "wall_seconds": wall,
        "tokens_estimated": workflow.config.get("provider") == "mock",
    }


def review_penalties(tasks: list[m.Task]) -> dict[str, tuple[float, str]]:
    """Map task category -> (quality multiplier, reason) from review findings."""
    penalties: dict[str, tuple[float, str]] = {}
    for task in tasks:
        if task.category != C.ADVERSARIAL_REVIEW or task.status != TaskStatus.SUCCEEDED:
            continue
        for finding in ReviewReport.model_validate(task.result).findings:
            if finding.check == "leakage_independent_audit" and finding.severity == "critical":
                penalties[C.DATA_QUALITY] = (PENALTY_MISSED_LEAK, "reviewer found leakage the audit missed")
            if finding.check == "claim_recomputation":
                penalties[C.EVALUATION] = (PENALTY_UNSUPPORTED_CLAIM, "reviewer could not support a claim")
    return penalties


def record_routing_feedback(session: Session, workflow: m.Workflow) -> int:
    """Create one feedback record per routed task and fold them into the bandit policy."""
    tasks = list(session.scalars(select(m.Task).where(m.Task.workflow_id == workflow.id)))
    penalties = review_penalties(tasks)
    cost_ref = float(workflow.config.get("routing_cost_ref", DEFAULT_COST_REF))
    created: list[m.RoutingFeedback] = []
    for task in tasks:
        if task.status not in (TaskStatus.SUCCEEDED, TaskStatus.FAILED) or "features" not in task.routing:
            continue
        already = session.scalar(select(m.RoutingFeedback.id).where(m.RoutingFeedback.task_id == task.id))
        if already:
            continue
        executions = list(
            session.scalars(
                select(m.AgentExecution).where(m.AgentExecution.task_id == task.id, m.AgentExecution.attempt > 0)
            )
        )
        final = max(executions, key=lambda e: e.attempt, default=None)
        if final is None:
            continue
        quality = float((task.evaluation or {}).get("score", 0.0))
        multiplier, reason = penalties.get(task.category, (1.0, None))
        success = task.status == TaskStatus.SUCCEEDED and final.status == ExecutionStatus.SUCCEEDED
        outcome = Outcome(
            success=success,
            quality=quality * multiplier,
            # Retries count against the agent that was finally chosen only for its own attempt.
            latency_s=final.latency_ms / 1000,
            sandbox_seconds=final.sandbox_seconds,
            cost_usd=final.cost_usd,
        )
        feedback = router.record_feedback(
            session,
            workflow_id=workflow.id,
            task_id=task.id,
            agent_name=task.routing["agent"],
            category=task.category,
            features=task.routing["features"],
            strategy=task.routing.get("strategy", "static"),
            outcome=outcome,
            latency_ref_s=float(task.timeout_s),
            cost_ref=cost_ref,
        )
        if reason:
            feedback.components = {**feedback.components, "reviewer_rejected": True, "penalty_reason": reason}
        created.append(feedback)
    if created:
        session.flush()
        policy = router.update_policy(session, created)
        bus.emit(session, workflow.id, "routing.policy_updated", {"version": policy.version, "feedback": len(created)})
    return len(created)


def build_summary(session: Session, workflow: m.Workflow) -> dict[str, Any]:
    tasks = list(session.scalars(select(m.Task).where(m.Task.workflow_id == workflow.id).order_by(m.Task.created_at)))
    counts: dict[str, int] = {}
    for task in tasks:
        counts[task.status] = counts.get(task.status, 0) + 1
    report = next((t.result for t in reversed(tasks) if t.category == C.REPORTING and t.result), None)
    reviews = [t.result for t in tasks if t.category == C.ADVERSARIAL_REVIEW and t.result]
    evaluations = [t.result for t in tasks if t.category == C.EVALUATION and t.result]
    final = evaluations[-1] if evaluations else None
    return {
        "headline": report["headline"] if report else None,
        "task_counts": counts,
        "review_rounds": len(reviews),
        "final_review_verdict": reviews[-1]["verdict"] if reviews else None,
        "selected": final["selected_key"] if final else None,
        "design": final["design"] if final else None,
        "criteria_met": final["criteria_met"] if final else {},
        "supported_claims": sum(1 for c in final["claims"] if c["supported"]) if final else 0,
        "claims": len(final["claims"]) if final else 0,
        "anomalies": anomaly.detect(session, workflow.id),
    }
