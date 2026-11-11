"""Project and workflow creation."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import models as m

DEFAULT_BUDGET = {"max_hypotheses": 6, "optuna_trials": 6, "replication_splits": 5}
DEFAULT_FEATURES = {
    "single_agent": False,
    "dynamic_agents": True,
    "memory": True,
    "review": True,
    "adaptive_allocation": True,
}


def build_config(project: m.Project, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve a workflow configuration from settings, the project and request overrides.

    Limits can only be lowered by a request, never raised above the configured ceilings.
    """
    settings = get_settings()
    overrides = overrides or {}
    ceilings = settings.limits.model_dump()
    requested = overrides.get("limits", {})
    limits = {key: min(int(requested.get(key, value)), int(value)) for key, value in ceilings.items()}
    budget = {**DEFAULT_BUDGET, **project.budget, **overrides.get("budget", {})}
    if "max_experiment_runs" in budget:
        limits["max_experiment_runs"] = min(int(budget["max_experiment_runs"]), limits["max_experiment_runs"])
    return {
        "provider": overrides.get("provider", settings.llm_provider),
        "executor": overrides.get("executor", settings.executor),
        "routing": overrides.get("routing", "linucb"),
        "features": {**DEFAULT_FEATURES, **overrides.get("features", {})},
        "limits": limits,
        "budget": budget,
        "dataset": {
            "preset": project.constraints.get("dataset_preset", "synthetic_imbalanced"),
            "seed": int(project.constraints.get("dataset_seed", 7)),
            **overrides.get("dataset", {}),
        },
        "split_seed": int(overrides.get("split_seed", 42)),
        "search_seed": int(overrides.get("search_seed", 0)),
        # Partial runs, pre-requested specialists, forced routing and fault injection are
        # used by the benchmark harness and tests.
        **{k: overrides[k] for k in ("stages", "request_specialists", "forced_agents", "faults") if overrides.get(k)},
    }


def create_project(
    session: Session,
    *,
    name: str,
    objective: str,
    constraints: dict[str, Any] | None = None,
    budget: dict[str, Any] | None = None,
    dataset_id: Any = None,
    is_demo: bool = False,
) -> m.Project:
    project = m.Project(
        name=name,
        objective=objective,
        constraints=constraints or {},
        budget=budget or {},
        dataset_id=dataset_id,
        is_demo=is_demo,
    )
    session.add(project)
    session.flush()
    return project


def create_workflow(session: Session, project: m.Project, overrides: dict[str, Any] | None = None) -> m.Workflow:
    workflow = m.Workflow(project_id=project.id, config=build_config(project, overrides))
    session.add(workflow)
    session.flush()
    return workflow
