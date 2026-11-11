"""Deterministic acceptance checks applied to every task output.

The score in [0, 1] is the quality signal used for routing rewards and reliability
statistics. It is computed from stored facts, never from an agent's own confidence.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.agents.runtime import SkillContext
from app.database import models as m
from app.evaluation.verification import DISCREPANCY_TOLERANCE
from app.schemas import contracts as c
from app.schemas.enums import RunStatus

DEEP_AUDIT_CHECKS = 7  # number of checks in the deep leakage audit
# An optimisation task scores 0.5 for matching the untuned model and 1.0 for improving
# the validation metric by this much or more.
OPTIMIZATION_FULL_CREDIT_GAIN = 0.05


def evaluate_output(ctx: SkillContext, output: c.Contract) -> dict[str, Any]:
    checks: dict[str, bool] = {"schema_valid": True}
    score = 1.0
    if isinstance(output, c.PlanOutput):
        categories = {t.category for t in output.tasks}
        checks["has_evaluation"] = "evaluation" in categories
        checks["has_report"] = "reporting" in categories
    elif isinstance(output, c.ResearchSummary):
        stored = set(
            ctx.session.scalars(
                select(m.EvidenceSource.source_ref).where(m.EvidenceSource.workflow_id == ctx.workflow.id)
            )
        )
        facts = [e for e in output.evidence if e.kind == "retrieved_fact"]
        checks["has_evidence"] = bool(facts)
        checks["facts_have_stored_sources"] = all(e.source_ref in stored for e in facts)
    elif isinstance(output, c.HypothesisSet):
        checks["all_testable"] = all(h.validation_strategy and h.comparison for h in output.hypotheses)
    elif isinstance(output, c.LeakageReport):
        score = min(1.0, len(set(output.checks_run) - {"memory_recall"}) / DEEP_AUDIT_CHECKS)
        checks["checks_executed"] = bool(output.checks_run)
    elif isinstance(output, c.ExperimentResult):
        ok = [r for r in output.runs if r.status == RunStatus.SUCCEEDED]
        checks["has_successful_run"] = bool(ok)
        if output.kind == "optimization":
            gain = float(output.search.get("improvement_over_untuned", 0.0))
            score = min(1.0, max(0.0, 0.5 + 0.5 * gain / OPTIMIZATION_FULL_CREDIT_GAIN))
        elif output.kind == "replication":
            score = len(ok) / max(1, len(output.runs))
    elif isinstance(output, c.EvaluationReport):
        checks["metrics_verified"] = all(
            cmp.max_metric_discrepancy <= DISCREPANCY_TOLERANCE for cmp in output.comparisons
        )
        checks["baseline_present"] = any(cmp.experiment_key == output.baseline_key for cmp in output.comparisons)
    elif isinstance(output, c.ReviewReport):
        checks["checks_executed"] = len(output.checks_run) >= 5
    elif isinstance(output, c.ReportOutput):
        checks["report_written"] = bool(output.artifact_ids)
    passed = all(checks.values())
    return {"passed": passed, "score": score if passed else 0.0, "checks": checks}


def summarise(output: c.Contract) -> dict[str, Any]:
    """Compact, typed summary of a result for hand-off messages."""
    summary: dict[str, Any] = {"schema": type(output).__name__}
    for name, value in output.model_dump(mode="json").items():
        if isinstance(value, str | int | float | bool) or value is None:
            summary[name] = value if not isinstance(value, str) else value[:200]
        elif isinstance(value, list):
            summary[f"n_{name}"] = len(value)
    return summary
