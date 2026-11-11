"""Unit tests: agent contracts, planner output validation, task graph, task lifecycle."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.coordination.graph import GraphError, topological_order, validate_specs
from app.coordination.lifecycle import ALLOWED, InvalidTransition, transition
from app.providers.base import LLMRequest
from app.providers.mock import MockProvider
from app.schemas import contracts as c
from app.schemas.enums import TaskCategory, TaskStatus
from tests.conftest import make_workflow, tasks_of


def spec(key: str, deps: list[str] | None = None, schema: str = "ResearchSummary") -> c.TaskSpec:
    return c.TaskSpec(
        key=key, title=f"task {key}", category=TaskCategory.RESEARCH, depends_on=deps or [], output_schema=schema
    )


def test_hypothesis_contract_rejects_untestable_statements() -> None:
    good = dict(
        key="h1",
        statement="Class weighting improves test PR-AUC over the baseline.",
        independent_variable="class weighting",
        dependent_variable="test pr_auc",
        comparison="weighted vs unweighted",
        expected_outcome="higher pr_auc",
        confounders=["regularisation"],
        validation_strategy="paired comparison with a confidence interval",
        technique="class_weighting",
    )
    c.HypothesisSpec(**good)
    with pytest.raises(ValidationError):
        c.HypothesisSpec(**{**good, "validation_strategy": "trust me"})
    with pytest.raises(ValidationError):
        c.HypothesisSpec(**{**good, "confounders": []})
    with pytest.raises(ValidationError):
        c.HypothesisSpec(**{**good, "statement": "Better is better."})


def test_retrieved_fact_requires_a_source() -> None:
    with pytest.raises(ValidationError):
        c.EvidenceItem(
            source_ref="",
            title="t",
            citation="",
            claim="A claim with no source at all.",
            kind="retrieved_fact",
            relevance=0.5,
            quality=0.5,
        )


def test_contracts_forbid_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        c.TaskSpec(key="aa", title="abc", category="research", output_schema="ResearchSummary", grant_admin=True)


def test_planner_output_is_a_valid_dag() -> None:
    provider = MockProvider()
    request = LLMRequest("planning", "task_graph", "system", "prompt", {"budget": {"optuna_trials": 3}})
    plan = provider.generate(request, c.PlanOutput).output
    order = validate_specs(plan.tasks, max_tasks=60)
    position = {key: i for i, key in enumerate(order)}
    for task in plan.tasks:
        assert all(position[dep] < position[task.key] for dep in task.depends_on)
    categories = [t.category for t in plan.tasks]
    assert categories.index("evaluation") < categories.index("adversarial_review") < categories.index("reporting")
    no_search = provider.generate(
        LLMRequest("planning", "task_graph", "s", "p", {"budget": {"optuna_trials": 0}}), c.PlanOutput
    ).output
    assert "optimization" not in [t.category for t in no_search.tasks]


@pytest.mark.parametrize(
    ("specs", "message"),
    [
        ([spec("aa", ["cc"]), spec("bb", ["aa"]), spec("cc", ["bb"])], "cycle"),
        ([spec("aa", ["aa"])], "itself"),
        ([spec("aa", ["zz"])], "unknown tasks"),
        ([spec("aa"), spec("aa")], "duplicate"),
        ([spec("aa", schema="Nope")], "unknown output schema"),
        ([spec(f"t{i}") for i in range(6)], "limit"),
    ],
)
def test_graph_validation_rejects_invalid_plans(specs: list[c.TaskSpec], message: str) -> None:
    with pytest.raises(GraphError, match=message):
        validate_specs(specs, max_tasks=5)


def test_topological_order_is_deterministic() -> None:
    deps = {"d": ["b", "c"], "b": ["a"], "c": ["a"], "a": []}
    assert topological_order(deps) == ["a", "b", "c", "d"]


def test_lifecycle_allows_only_declared_transitions(db) -> None:
    from app.database import models as m
    from app.orchestration import commander

    workflow = db.get_one(m.Workflow, make_workflow())
    commander.bootstrap_tasks(db, workflow)
    task = tasks_of(db, workflow.id)["charter"]
    with pytest.raises(InvalidTransition):
        transition(db, task, TaskStatus.SUCCEEDED)  # queued -> succeeded skips running
    transition(db, task, TaskStatus.RUNNING)
    transition(db, task, TaskStatus.RETRYING, reason="boom")
    transition(db, task, TaskStatus.RUNNING)
    transition(db, task, TaskStatus.SUCCEEDED)
    assert task.finished_at is not None
    for terminal in (TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED):
        assert ALLOWED[terminal] == set()
    with pytest.raises(InvalidTransition):
        transition(db, task, TaskStatus.RUNNING)


def test_adding_tasks_cannot_create_a_cycle_or_exceed_the_limit(db) -> None:
    from app.database import models as m
    from app.orchestration import commander

    workflow = db.get_one(m.Workflow, make_workflow({"limits": {"max_tasks": 4}}))
    commander.bootstrap_tasks(db, workflow)
    commander.add_tasks(db, workflow, [spec("research", ["plan"])], created_by="test")
    with pytest.raises(GraphError):
        commander.add_tasks(db, workflow, [spec("x1"), spec("x2")], created_by="test")
    with pytest.raises(GraphError):
        commander.add_tasks(db, workflow, [spec("charter")], created_by="test")
