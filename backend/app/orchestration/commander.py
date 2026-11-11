"""Commander logic that runs between task batches: materialising the plan, forming the
team, expanding experiments, allocating budget and deciding on refinement."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import registry
from app.agents.definitions import GENERALIST_DEFINITION, SPECIALIST_TEMPLATES
from app.agents.runtime import SkillContext
from app.coordination import bus
from app.coordination.graph import GraphError, topological_order, validate_specs
from app.coordination.resources import Demand, allocate, uniform_allocate
from app.database import models as m
from app.experiments.tracker import run_budget, runs_used
from app.providers.base import LLMProvider
from app.schemas.contracts import (
    AgentSpecProposal,
    EvaluationReport,
    ExperimentPlan,
    PlanOutput,
    ReviewReport,
    TaskSpec,
    TeamProposal,
)
from app.schemas.enums import MessageType, TaskStatus
from app.schemas.enums import TaskCategory as C

log = structlog.get_logger(__name__)
MAX_REPLICATION_KEYS = 6
MIN_REPLICATION_SPLITS = 3
# Relative value of one more unit of each kind of work (see coordination/resources.py).
VALUE_REPRODUCTION = 5.0
VALUE_REPLICATION_SPLIT = 3.0
VALUE_OPTIMIZATION_TRIAL = 2.0


def features(workflow: m.Workflow) -> dict[str, Any]:
    return dict(workflow.config.get("features", {}))


def limits(workflow: m.Workflow) -> dict[str, Any]:
    return dict(workflow.config.get("limits", {}))


def idempotency_key(workflow: m.Workflow, key: str, task_input: dict[str, Any]) -> str:
    payload = f"{workflow.id}:{key}:{json.dumps(task_input, sort_keys=True, default=str)}"
    return hashlib.sha256(payload.encode()).hexdigest()


def all_tasks(session: Session, workflow: m.Workflow) -> list[m.Task]:
    return list(session.scalars(select(m.Task).where(m.Task.workflow_id == workflow.id).order_by(m.Task.created_at)))


def add_tasks(session: Session, workflow: m.Workflow, specs: list[TaskSpec], created_by: str) -> list[m.Task]:
    """Validate and insert tasks. The combined graph must stay acyclic and within limits."""
    existing = {t.key: t for t in all_tasks(session, workflow)}
    max_tasks = int(limits(workflow).get("max_tasks", 60))
    if len(existing) + len(specs) > max_tasks:
        raise GraphError(f"task limit {max_tasks} would be exceeded")
    validate_specs(specs, max_tasks=max_tasks, existing=set(existing))
    created: dict[str, m.Task] = {}
    for spec in specs:
        task = m.Task(
            workflow_id=workflow.id,
            key=spec.key,
            title=spec.title,
            description=spec.description,
            category=spec.category,
            priority=spec.priority,
            complexity=spec.complexity,
            output_schema=spec.output_schema,
            input=spec.input,
            acceptance_criteria=spec.acceptance_criteria,
            max_retries=int(limits(workflow).get("max_task_retries", 2)),
            timeout_s=int(limits(workflow).get("task_timeout_s", 600)),
            idempotency_key=idempotency_key(workflow, spec.key, spec.input),
            created_by=created_by,
        )
        session.add(task)
        created[spec.key] = task
    session.flush()
    for spec in specs:
        created[spec.key].dependencies = [created.get(d) or existing[d] for d in spec.depends_on]
    session.flush()
    check_acyclic(session, workflow)
    bus.emit(session, workflow.id, "graph.updated", {"added": [s.key for s in specs], "by": created_by})
    return list(created.values())


def check_acyclic(session: Session, workflow: m.Workflow) -> None:
    tasks = all_tasks(session, workflow)
    topological_order({t.key: [d.key for d in t.dependencies] for t in tasks})


def ensure_team(session: Session, workflow: m.Workflow) -> None:
    """Create the root agent and the core team (or the single generalist)."""
    if session.scalar(select(m.AgentInstance.id).where(m.AgentInstance.workflow_id == workflow.id)):
        return
    if features(workflow).get("single_agent"):
        definition = registry.upsert_definition(session, GENERALIST_DEFINITION)
        registry.instantiate(session, workflow, definition)
    else:
        registry.core_team(session, workflow)
    bus.emit(session, workflow.id, "team.formed", {"single_agent": bool(features(workflow).get("single_agent"))})


def bootstrap_tasks(session: Session, workflow: m.Workflow) -> None:
    if all_tasks(session, workflow):
        return
    add_tasks(
        session,
        workflow,
        [
            TaskSpec(key="charter", title="Write the project charter", category=C.CHARTER,
                     output_schema="ProjectCharter", priority=10, complexity=0.3,
                     acceptance_criteria=["at least one measurable success criterion"]),
            TaskSpec(key="plan", title="Plan the task graph", category=C.PLANNING, depends_on=["charter"],
                     output_schema="PlanOutput", priority=10, complexity=0.5,
                     acceptance_criteria=["valid DAG", "covers evaluation and reporting"]),
        ],
        created_by="system",
    )  # fmt: skip


def materialise_plan(session: Session, workflow: m.Workflow, plan_task: m.Task) -> None:
    plan = PlanOutput.model_validate(plan_task.result)
    specs = list(plan.tasks)
    if not features(workflow).get("review", True):
        # Ablation: remove review tasks and connect their dependants to their dependencies.
        removed = {s.key: s.depends_on for s in specs if s.category == C.ADVERSARIAL_REVIEW}
        specs = [
            s.model_copy(update={"depends_on": [x for d in s.depends_on for x in removed.get(d, [d])]})
            for s in specs
            if s.key not in removed
        ]
    stages = workflow.config.get("stages")
    if stages:
        # Partial run: keep the named tasks and everything they depend on.
        by_key = {s.key: s for s in specs}
        keep: set[str] = set()
        frontier = [k for k in stages if k in by_key]
        while frontier:
            key = frontier.pop()
            if key not in keep:
                keep.add(key)
                frontier += by_key[key].depends_on
        specs = [s for s in specs if s.key in keep]
    specs = [s if s.depends_on else s.model_copy(update={"depends_on": [plan_task.key]}) for s in specs]
    add_tasks(session, workflow, specs, created_by="strategic_planner")


def form_specialists(
    session: Session, workflow: m.Workflow, provider: LLMProvider, requested: list[tuple[str, str]] | None = None
) -> list[str]:
    """Ask the Commander which specialists the plan justifies and spawn them, bounded."""
    flags = features(workflow)
    if flags.get("single_agent") or not flags.get("dynamic_agents", True):
        return []
    commander = session.scalar(
        select(m.AgentInstance).where(m.AgentInstance.workflow_id == workflow.id, m.AgentInstance.depth == 0)
    )
    charter_task = session.scalar(select(m.Task).where(m.Task.workflow_id == workflow.id, m.Task.key == "charter"))
    if commander is None or charter_task is None:
        return []
    instances = session.scalars(select(m.AgentInstance).where(m.AgentInstance.workflow_id == workflow.id)).all()
    present = {i.name for i in instances}
    slots = int(limits(workflow).get("max_agents", 12)) - len(instances)
    ctx = SkillContext(session, workflow, charter_task, commander, provider)
    proposal = ctx.llm(
        TeamProposal,
        purpose="team_formation",
        prompt="Decide which specialists, if any, this plan justifies. Only request a "
        "specialist when a task needs it; every request must stay within its template.",
        context={
            "tasks": [{"category": t.category, "complexity": t.complexity} for t in all_tasks(session, workflow)],
            "templates": [
                registry.template_as_proposal_fields(name) for name in SPECIALIST_TEMPLATES if name not in present
            ],
            "requires_leakage_check": workflow.charter.get("requires_leakage_check", False),
            "requested": requested or [],
            "slots": max(0, slots),
        },
    )
    session.add(
        m.AgentExecution(
            workflow_id=workflow.id,
            task_id=charter_task.id,
            agent_instance_id=commander.id,
            attempt=0,
            status="succeeded",
            model=ctx.usage.model,
            llm_calls=ctx.usage.llm_calls,
            input_tokens=ctx.usage.input_tokens,
            output_tokens=ctx.usage.output_tokens,
            cost_usd=ctx.usage.cost_usd,
            output_valid=True,
        )
    )
    spawned: list[str] = []
    for spec in proposal.specialists:
        try:
            spawned.append(registry.spawn_specialist(session, workflow, commander, spec).name)
        except registry.SpawnRejected as exc:
            bus.emit(session, workflow.id, "agent.spawn_rejected", {"template": spec.template, "reason": str(exc)})
    return spawned


def spawn_from_template(session: Session, workflow: m.Workflow, template: str, reason: str) -> str | None:
    """Spawn one catalogue specialist at runtime, if dynamic agents are enabled."""
    flags = features(workflow)
    if flags.get("single_agent") or not flags.get("dynamic_agents", True):
        return None
    commander = session.scalar(
        select(m.AgentInstance).where(m.AgentInstance.workflow_id == workflow.id, m.AgentInstance.depth == 0)
    )
    if commander is None:
        return None
    proposal = AgentSpecProposal(**registry.template_as_proposal_fields(template), reason=reason)
    try:
        return registry.spawn_specialist(session, workflow, commander, proposal).name
    except registry.SpawnRejected as exc:
        bus.emit(session, workflow.id, "agent.spawn_rejected", {"template": template, "reason": str(exc)})
        return None


def expand_experiments(session: Session, workflow: m.Workflow, design_task: m.Task) -> None:
    """Turn an experiment plan into one task per experiment and allocate the run budget."""
    plan = ExperimentPlan.model_validate(design_task.result)
    generation = int(design_task.input.get("generation", 0))
    specs = [
        TaskSpec(
            key=f"exp_{spec.key}"[:60],
            title=f"Run: {spec.name}",
            category=C.EXPERIMENT,
            depends_on=[design_task.key],
            output_schema="ExperimentResult",
            priority=7 if spec.kind == "baseline" else 6,
            complexity=0.3,
            acceptance_criteria=["sandbox run succeeds", "metrics reproduced from predictions"],
            # A failed candidate does not stop the workflow; a failed baseline does.
            input={"spec": spec.model_dump(mode="json"), "generation": generation, "optional": spec.kind != "baseline"},
        )
        for spec in (plan.baseline, *plan.candidates)
    ]
    created = add_tasks(session, workflow, specs, created_by="commander")
    for task in all_tasks(session, workflow):
        if design_task in task.dependencies and task.category in (C.OPTIMIZATION, C.EVALUATION):
            task.dependencies = [*task.dependencies, *created]
    session.flush()
    check_acyclic(session, workflow)

    budget = dict(workflow.config.get("budget", {}))
    remaining = run_budget(workflow) - runs_used(session, workflow.id) - len(specs)
    rounds = int(limits(workflow).get("max_refinement_rounds", 2))
    has_optimization = any(
        t.category == C.OPTIMIZATION and t.status == TaskStatus.QUEUED for t in all_tasks(session, workflow)
    )
    demands = [
        Demand("reproductions", 1, rounds + 1, 1.0, VALUE_REPRODUCTION, decay=0.5),
        Demand(
            "replication_splits",
            MIN_REPLICATION_SPLITS,
            int(budget.get("replication_splits", 5)),
            # Replication repeats the baseline, the selected model and supported candidates.
            float(min(MAX_REPLICATION_KEYS, 1 + len(plan.candidates))),
            VALUE_REPLICATION_SPLIT,
            decay=0.7,
        ),
    ]
    if has_optimization:
        demands.append(
            Demand(
                "optimization_trials", 2, int(budget.get("optuna_trials", 6)), 2.0, VALUE_OPTIMIZATION_TRIAL, decay=0.9
            )
        )
    if features(workflow).get("adaptive_allocation", True):
        allocation, method = allocate(remaining, demands), "integer_program"
    else:
        # Non-adaptive: consumers take their maximum in execution order.
        ordered = sorted(demands, key=lambda d: {"optimization_trials": 0, "replication_splits": 1}.get(d.name, 2))
        allocation, method = uniform_allocate(remaining, ordered), "first_come"
    workflow.config = {
        **workflow.config,
        "allocation": {**allocation, "method": method, "budget_at_allocation": remaining},
    }
    bus.emit(
        session,
        workflow.id,
        "commander.allocation",
        {"allocation": allocation, "method": method, "remaining_runs": remaining, "experiments": len(specs)},
    )


def consider_refinement(session: Session, workflow: m.Workflow, review_task: m.Task) -> None:
    """Add a bounded refinement round when the reviewer demands actionable changes."""
    review = ReviewReport.model_validate(review_task.result)
    commander = session.scalar(
        select(m.AgentInstance).where(m.AgentInstance.workflow_id == workflow.id, m.AgentInstance.depth == 0)
    )
    for finding in review.findings:
        if finding.severity in ("major", "critical"):
            bus.send(
                session,
                workflow.id,
                MessageType.REVIEW_FINDING,
                sender=session.get(m.AgentInstance, review_task.assigned_agent_id),
                recipient=commander,
                task=review_task,
                payload={"check": finding.check, "severity": finding.severity, "detail": finding.detail},
            )
    if review.verdict != "revise":
        return
    round_no = int(review_task.input.get("round", 0)) + 1
    generation = int(review_task.input.get("generation", 0))

    def skip(reason: str) -> None:
        bus.emit(session, workflow.id, "commander.refinement_skipped", {"round": round_no, "reason": reason})

    if round_no > int(limits(workflow).get("max_refinement_rounds", 2)):
        return skip("refinement round limit reached; unresolved findings are reported")
    remaining = run_budget(workflow) - runs_used(session, workflow.id)
    exclusions = sorted(
        {f for a in review.required_actions if a.startswith("exclude_features:") for f in a.split(":", 1)[1].split(",")}
    )
    prefix = f"r{round_no}_"
    if exclusions:
        previous = list(
            session.scalars(
                select(m.Task).where(m.Task.workflow_id == workflow.id, m.Task.category == C.EXPERIMENT_DESIGN)
            )
        )
        carried = sorted({f for t in previous for f in t.input.get("extra_excluded", [])} | set(exclusions))
        new_generation = generation + 1
        specs = [
            TaskSpec(key=f"{prefix}experiment_design", title=f"Redesign experiments without {', '.join(exclusions)}",
                     category=C.EXPERIMENT_DESIGN, depends_on=[review_task.key], output_schema="ExperimentPlan",
                     priority=8, complexity=0.5, input={"generation": new_generation, "extra_excluded": carried}),
            TaskSpec(key=f"{prefix}evaluation", title="Re-evaluate after redesign", category=C.EVALUATION,
                     depends_on=[f"{prefix}experiment_design"], output_schema="EvaluationReport", priority=6,
                     complexity=0.6, input={"generation": new_generation, "round": round_no}),
        ]  # fmt: skip
        action = f"exclude features {exclusions} and rerun experiments"
    elif "replicate" in review.required_actions:
        evaluation = next(
            (EvaluationReport.model_validate(t.result) for t in reversed(all_tasks(session, workflow))
             if t.category == C.EVALUATION and t.status == TaskStatus.SUCCEEDED),
            None,
        )  # fmt: skip
        if evaluation is None:
            return skip("no evaluation to replicate")
        keys = [evaluation.baseline_key, evaluation.selected_key]
        keys += [c.experiment_key for c in evaluation.claims if c.supported]
        keys = list(dict.fromkeys(keys))[:MAX_REPLICATION_KEYS]
        splits = int(workflow.config.get("allocation", {}).get("replication_splits", MIN_REPLICATION_SPLITS))
        splits = min(splits, remaining // max(1, len(keys)))
        if splits < 2:
            return skip(f"sandbox budget too small to replicate ({remaining} runs left)")
        spawn_from_template(
            session, workflow, "statistical_analysis_specialist", "review requested replication analysis"
        )
        new_generation = generation
        specs = [
            TaskSpec(key=f"{prefix}replication", title=f"Replicate {len(keys)} models over {splits} partitions",
                     category=C.REPLICATION, depends_on=[review_task.key], output_schema="ExperimentResult",
                     priority=7, complexity=0.6, input={"keys": keys, "n_splits": splits, "generation": generation}),
            TaskSpec(key=f"{prefix}evaluation", title="Re-evaluate with replication", category=C.EVALUATION,
                     depends_on=[f"{prefix}replication"], output_schema="EvaluationReport", priority=6,
                     complexity=0.7, input={"generation": generation, "round": round_no}),
        ]  # fmt: skip
        action = f"replicate {keys} over {splits} partitions"
    else:
        return skip("review has no automatable action; unresolved findings are reported")
    specs.append(
        TaskSpec(key=f"{prefix}review", title=f"Adversarial review, round {round_no + 1}",
                 category=C.ADVERSARIAL_REVIEW, depends_on=[f"{prefix}evaluation"], output_schema="ReviewReport",
                 priority=6, complexity=0.7, input={"generation": new_generation, "round": round_no})
    )  # fmt: skip
    try:
        created = add_tasks(session, workflow, specs, created_by="commander")
    except GraphError as exc:
        return skip(str(exc))
    new_review = next(t for t in created if t.category == C.ADVERSARIAL_REVIEW)
    for task in all_tasks(session, workflow):
        if review_task in task.dependencies and task not in created and task.status == TaskStatus.QUEUED:
            task.dependencies = [new_review if d is review_task else d for d in task.dependencies]
    session.flush()
    check_acyclic(session, workflow)
    bus.send(
        session,
        workflow.id,
        MessageType.DIRECTIVE,
        sender=commander,
        recipient=None,
        payload={"refinement_round": round_no, "action": action, "trigger": review_task.key},
    )


def post_process(session: Session, workflow: m.Workflow, provider: LLMProvider) -> None:
    """Apply Commander decisions for newly completed tasks. Idempotent per task."""
    for task in all_tasks(session, workflow):
        if task.status != TaskStatus.SUCCEEDED or task.routing.get("post_processed"):
            continue
        if task.category == C.CHARTER:
            workflow.charter = dict(task.result or {})
        elif task.category == C.PLANNING:
            materialise_plan(session, workflow, task)
            requested = [
                (name, "requested by the run configuration") for name in workflow.config.get("request_specialists", [])
            ]
            form_specialists(session, workflow, provider, requested)
        elif task.category == C.EXPERIMENT_DESIGN:
            expand_experiments(session, workflow, task)
        elif task.category == C.ADVERSARIAL_REVIEW:
            consider_refinement(session, workflow, task)
        task.routing = {**task.routing, "post_processed": True}
        session.flush()
