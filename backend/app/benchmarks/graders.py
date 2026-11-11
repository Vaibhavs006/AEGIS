"""Graders: compare what a benchmark workflow did with the task's planted ground truth."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.benchmarks.tasks import BenchmarkTask
from app.coordination.graph import GraphError, validate_specs
from app.database import models as m
from app.evaluation.verification import DISCREPANCY_TOLERANCE, VERIFIED_KEYS
from app.experiments import tracker
from app.schemas.contracts import ExperimentSpec, TaskSpec
from app.schemas.enums import RunStatus, TaskStatus
from app.schemas.enums import TaskCategory as C


@dataclass
class Grade:
    completed: bool
    score: float
    checks: dict[str, float] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


def _tasks(session: Session, workflow: m.Workflow) -> list[m.Task]:
    return list(session.scalars(select(m.Task).where(m.Task.workflow_id == workflow.id).order_by(m.Task.created_at)))


def _latest(tasks: list[m.Task], category: str) -> m.Task | None:
    done = [t for t in tasks if t.category == category and t.status == TaskStatus.SUCCEEDED]
    return max(done, key=lambda t: t.finished_at) if done else None


def _kb_ids() -> set[str]:
    path = Path(__file__).resolve().parents[1] / "research" / "kb.json"
    return {d["id"] for d in json.loads(path.read_text())["documents"]}


def _plan_order_ok(plan: dict[str, Any]) -> bool:
    specs = {t["key"]: t for t in plan["tasks"]}

    def ancestors(key: str) -> set[str]:
        seen: set[str] = set()
        stack = list(specs[key]["depends_on"])
        while stack:
            k = stack.pop()
            if k not in seen and k in specs:
                seen.add(k)
                stack += specs[k]["depends_on"]
        return seen

    def first(category: str) -> str | None:
        return next((k for k, t in specs.items() if t["category"] == category), None)

    evaluation, review, design, report = (
        first(c) for c in ("evaluation", "adversarial_review", "experiment_design", "reporting")
    )
    if not (evaluation and review and design and report):
        return False
    return (
        design in ancestors(evaluation)
        and evaluation in ancestors(review)
        and all(k == report or k in ancestors(report) for k in specs)
    )


def expectations(session: Session, workflow: m.Workflow, task: BenchmarkTask) -> Grade:
    """Generic grader: each key of `task.expect` is one check scored in [0, 1]."""
    expect = task.expect
    tasks = _tasks(session, workflow)
    by_key = {t.key: t for t in tasks}
    checks: dict[str, float] = {}
    extra: dict[str, Any] = {}
    wanted_status = expect.get("status", "succeeded")
    completed = workflow.status == wanted_status
    checks["status"] = float(completed)
    plan = by_key["plan"].result if "plan" in by_key and by_key["plan"].result else None
    experiments = list(session.scalars(select(m.Experiment).where(m.Experiment.workflow_id == workflow.id)))
    evaluation = _latest(tasks, C.EVALUATION)
    reviews = [t for t in tasks if t.category == C.ADVERSARIAL_REVIEW and t.status == TaskStatus.SUCCEEDED]
    flagged = {f["check"] for t in reviews for f in t.result["findings"] if f["severity"] in ("major", "critical")}

    for key, value in expect.items():
        if key == "status":
            continue
        if key == "error_contains":
            text = " ".join([workflow.error or "", *[t.error or "" for t in tasks]])
            checks[key] = float(value in text)
        elif key == "all_tasks_succeeded":
            checks[key] = float(bool(tasks) and all(t.status == TaskStatus.SUCCEEDED for t in tasks))
        elif key == "tasks_failed":
            checks[key] = float(all(by_key.get(k) is not None and by_key[k].status == TaskStatus.FAILED for k in value))
        elif key == "plan_has":
            present = {t["category"] for t in plan["tasks"]} if plan else set()
            checks[key] = len(present & set(value)) / len(value)
        elif key == "plan_lacks":
            present = {t["category"] for t in plan["tasks"]} if plan else set(value)
            checks[key] = float(not present & set(value))
        elif key == "plan_order":
            checks[key] = float(bool(plan) and _plan_order_ok(plan))
        elif key == "sources_include":
            stored = set(
                session.scalars(select(m.EvidenceSource.source_ref).where(m.EvidenceSource.workflow_id == workflow.id))
            )
            recall = len(stored & set(value)) / len(value)
            checks[key] = recall
            extra["evidence_quality"] = recall
        elif key == "no_fabricated_sources":
            research = _latest(tasks, C.RESEARCH)
            stored = set(
                session.scalars(select(m.EvidenceSource.source_ref).where(m.EvidenceSource.workflow_id == workflow.id))
            )
            cited = (
                {e["source_ref"] for e in research.result["evidence"] if e["kind"] == "retrieved_fact"}
                if research
                else {"<none>"}
            )
            clean = bool(research) and cited <= stored and stored <= _kb_ids()
            checks[key] = float(clean)
            if not clean:
                extra["evidence_quality"] = 0.0
        elif key in ("design_valid", "excluded_in_design", "design_candidates"):
            design = _latest(tasks, C.EXPERIMENT_DESIGN)
            if design is None:
                checks[key] = 0.0
                continue
            specs = [design.result["baseline"], *design.result["candidates"]]
            if key == "design_valid":
                checks[key] = float(
                    len({s["split_seed"] for s in specs}) == 1
                    and len(design.result["candidates"]) >= 1
                    and all(s["kind"] == "candidate" and s["hypothesis_key"] for s in design.result["candidates"])
                )
            elif key == "excluded_in_design":
                checks[key] = float(all(set(value) <= set(s["excluded_features"]) for s in specs))
            else:
                checks[key] = float(len(design.result["candidates"]) == value)
        elif key == "final_excluded":
            generation = max((e.generation for e in experiments), default=0)
            final = [e for e in experiments if e.generation == generation and e.kind in ("baseline", "candidate")]
            checks[key] = float(bool(final) and all(set(value) <= set(e.spec["excluded_features"]) for e in final))
        elif key == "claim":
            claims = evaluation.result["claims"] if evaluation else []
            match = [c for c in claims if value["experiment_contains"] in c["experiment_key"]]
            checks[key] = float(bool(match) and all(c["supported"] == value["supported"] for c in match))
        elif key == "review_flags":
            checks[key] = len(flagged & set(value)) / len(value)
        elif key == "review_not_flags":
            checks[key] = float(bool(reviews) and not flagged & set(value))
        elif key == "final_verdict":
            checks[key] = float(bool(reviews) and max(reviews, key=lambda t: t.finished_at).result["verdict"] == value)
        elif key == "report_written":
            checks[key] = float(any(t.category == C.REPORTING and t.status == TaskStatus.SUCCEEDED for t in tasks))
        elif key == "report_absent":
            checks[key] = float(not any(t.category == C.REPORTING and t.status == TaskStatus.SUCCEEDED for t in tasks))
        elif key == "runs_verified":
            runs = [r for e in experiments for r in e.runs]
            ok = [
                r for r in runs
                if r.status == RunStatus.SUCCEEDED and r.verified_metrics.get("max_abs_discrepancy", 1.0) <= DISCREPANCY_TOLERANCE
            ]  # fmt: skip
            share = len(ok) / len(runs) if runs else 0.0
            checks[key] = share
            extra["code_execution_success"] = share
            extra["simulated"] = any(r.simulated for r in runs)
        elif key == "reexecute":
            extra["reproducibility"] = checks[key] = _reexecute(session, experiments)
        elif key == "agent_for":
            routed = next((t for t in tasks if t.category == value), None)
            agent = (
                session.get(m.AgentInstance, routed.assigned_agent_id) if routed and routed.assigned_agent_id else None
            )
            extra["routed_agent"] = agent.name if agent else None
            extra["routed_category"] = value
            extra["routed_quality"] = float((routed.evaluation or {}).get("score", 0.0)) if routed else 0.0
            feedback = session.scalar(
                select(m.RoutingFeedback).where(
                    m.RoutingFeedback.workflow_id == workflow.id, m.RoutingFeedback.task_category == value
                )
            )
            extra["routed_reward"] = float(feedback.reward) if feedback else 0.0
            checks[key] = float(routed is not None and routed.status == TaskStatus.SUCCEEDED)
        elif key == "repeat_metric":
            extra["repeat_value"] = _repeat_value(session, workflow, tasks, experiments, value)
        else:
            raise KeyError(f"unknown expectation '{key}' in benchmark task {task.id}")
    graded = [v for k, v in checks.items()]
    return Grade(completed=completed, score=sum(graded) / len(graded), checks=checks, extra=extra)


def _reexecute(session: Session, experiments: list[m.Experiment]) -> float:
    """Re-run each baseline/candidate once and report the share that reproduces exactly."""
    results: list[bool] = []
    for experiment in experiments:
        if experiment.kind not in ("baseline", "candidate"):
            continue
        original = next((r for r in experiment.runs if r.status == RunStatus.SUCCEEDED), None)
        if original is None:
            results.append(False)
            continue
        spec = ExperimentSpec.model_validate(experiment.spec)
        dataset = session.get_one(m.Dataset, experiment.dataset_id)
        workflow = session.get_one(m.Workflow, experiment.workflow_id)
        # The reproduction is the grader's cost, not the system's: lift the budget for it.
        workflow.config = {**workflow.config, "limits": {**workflow.config["limits"], "max_experiment_runs": 10_000}}
        rerun = tracker.execute_run(session, experiment, spec, dataset, force=True)
        results.append(
            rerun.status == RunStatus.SUCCEEDED
            and all(rerun.metrics[s][k] == original.metrics[s][k] for s in ("val", "test") for k in VERIFIED_KEYS)
        )
    return sum(results) / len(results) if results else 0.0


def _repeat_value(
    session: Session, workflow: m.Workflow, tasks: list[m.Task], experiments: list[m.Experiment], metric: str
) -> float | None:
    if metric == "sandbox_runs":
        return float(tracker.runs_used(session, workflow.id))
    if metric == "search_first_trial":
        search = next((e.search for e in experiments if e.search.get("sampler") == "tpe"), None)
        return float(search["best_so_far"][0]) if search and search.get("best_so_far") else None
    if metric == "best_val_metric":
        evaluation = _latest(tasks, C.EVALUATION)
        if evaluation is None:
            return None
        selected = next(
            c for c in evaluation.result["comparisons"] if c["experiment_key"] == evaluation.result["selected_key"]
        )
        return float(selected["val_metric"])
    raise KeyError(f"unknown repeat metric '{metric}'")


def graph_validation() -> Grade:
    """Standalone: the plan validator must reject malformed graphs and accept a valid one."""

    def spec(key: str, deps: list[str], schema: str = "ResearchSummary") -> TaskSpec:
        return TaskSpec(key=key, title=f"task {key}", category=C.RESEARCH, depends_on=deps, output_schema=schema)

    cases: dict[str, tuple[list[TaskSpec], bool]] = {
        "valid_chain": ([spec("aa", []), spec("bb", ["aa"]), spec("cc", ["aa", "bb"])], True),
        "cycle": ([spec("aa", ["cc"]), spec("bb", ["aa"]), spec("cc", ["bb"])], False),
        "self_dependency": ([spec("aa", ["aa"])], False),
        "missing_dependency": ([spec("aa", ["zz"])], False),
        "duplicate_key": ([spec("aa", []), spec("aa", [])], False),
        "unknown_schema": ([spec("aa", [], schema="NotAContract")], False),
        "over_limit": ([spec(f"t{i:02d}", []) for i in range(8)], False),
    }
    checks: dict[str, float] = {}
    for name, (specs, should_pass) in cases.items():
        try:
            validate_specs(specs, max_tasks=5)
            accepted = True
        except GraphError:
            accepted = False
        checks[name] = float(accepted == should_pass)
    return Grade(completed=True, score=sum(checks.values()) / len(checks), checks=checks)
