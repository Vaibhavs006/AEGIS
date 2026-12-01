"""Integration tests: orchestration, persistence, retries, recovery, cancellation, Celery."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.database import models as m
from app.database.base import session_scope
from app.experiments import tracker
from app.orchestration.workflow import run_workflow
from tests.conftest import make_workflow, tasks_of


def _events(session, workflow_id, type_: str) -> list[m.WorkflowEvent]:
    return list(
        session.scalars(
            select(m.WorkflowEvent)
            .where(m.WorkflowEvent.workflow_id == workflow_id, m.WorkflowEvent.type == type_)
            .order_by(m.WorkflowEvent.seq)
        )
    )


@pytest.fixture(scope="module")
def finished() -> object:
    """One complete workflow shared by the read-only assertions below."""
    workflow_id = make_workflow({"budget": {"max_hypotheses": 3}})
    assert run_workflow(workflow_id) == "succeeded"
    return workflow_id


def test_full_workflow_produces_a_report_through_multiple_agents(finished) -> None:
    with session_scope() as db:
        workflow = db.get_one(m.Workflow, finished)
        tasks = tasks_of(db, finished)
        assert all(t.status == "succeeded" for t in tasks.values()), {k: t.error for k, t in tasks.items() if t.error}
        agents = {db.get(m.AgentInstance, t.assigned_agent_id).name for t in tasks.values()}
        assert len(agents) >= 7 and {"commander", "strategic_planner", "adversarial_reviewer"} <= agents
        assert {"dataset_quality_specialist", "optimization_specialist"} <= agents  # spawned dynamically
        assert workflow.charter["success_criteria"] and workflow.summary["headline"]
        assert workflow.usage["llm_calls"] > 0 and workflow.usage["tokens_estimated"] is True
        kinds = {
            a.kind for a in db.scalars(select(m.GeneratedArtifact).where(m.GeneratedArtifact.workflow_id == finished))
        }
        assert {"report", "package", "chart", "evaluation"} <= kinds


def test_report_contains_only_labelled_measured_content(finished) -> None:
    with session_scope() as db:
        report = db.scalar(
            select(m.GeneratedArtifact).where(
                m.GeneratedArtifact.workflow_id == finished, m.GeneratedArtifact.kind == "report"
            )
        )
        text = Path(report.path).read_text()
        evaluation = [t for t in tasks_of(db, finished).values() if t.category == "evaluation"][-1].result
    assert "Synthetic data" in text and "Simulated execution" in text and "Rule-based reasoning" in text
    selected = next(c for c in evaluation["comparisons"] if c["experiment_key"] == evaluation["selected_key"])
    assert f"{selected['test_metrics']['pr_auc']:.4f}" in text
    assert all(c["metrics_verified"] for c in evaluation["comparisons"])


def test_review_drives_bounded_refinement(finished) -> None:
    with session_scope() as db:
        tasks = tasks_of(db, finished)
        first = tasks["review"].result
        if first["verdict"] == "revise":
            assert "r1_review" in tasks and "r1_evaluation" in tasks
            assert "r3_review" not in tasks  # max_refinement_rounds = 2
            final_eval = tasks["r1_evaluation"].result
            assert final_eval["design"] == "repeated_splits"
            for claim in final_eval["claims"]:
                assert not (claim["supported"] and claim["basis"] == "single_split")
        assert tasks["review"].result["reproduction"]["reproduced"] is True
        assert len(first["checks_run"]) >= 10


def test_messages_events_and_checkpoints_are_persisted(finished) -> None:
    with session_scope() as db:
        types = dict(
            db.execute(
                select(m.AgentMessage.type, func.count())
                .where(m.AgentMessage.workflow_id == finished)
                .group_by(m.AgentMessage.type)
            ).all()
        )
        n_tasks = len(tasks_of(db, finished))
        assert types["task_assignment"] >= n_tasks and types["result_handoff"] == n_tasks
        assert types.get("agent_spawned", 0) >= 2
        states = list(
            db.scalars(
                select(m.WorkflowState).where(m.WorkflowState.workflow_id == finished).order_by(m.WorkflowState.seq)
            )
        )
        assert [s.seq for s in states] == list(range(1, len(states) + 1))
        assert states[0].phase == "intake" and states[-1].phase == "finished"
        assert set(states[-1].state["tasks"].values()) == {"succeeded"}
        seqs = [e.seq for e in db.scalars(select(m.WorkflowEvent).where(m.WorkflowEvent.workflow_id == finished))]
        assert len(seqs) == len(set(seqs))


def test_rerunning_a_finished_workflow_is_a_no_op(finished) -> None:
    with session_scope() as db:
        before = (tracker.runs_used(db, finished), len(tasks_of(db, finished)))
    assert run_workflow(finished) == "succeeded"
    with session_scope() as db:
        assert (tracker.runs_used(db, finished), len(tasks_of(db, finished))) == before


def test_routing_feedback_updates_a_versioned_policy(finished) -> None:
    with session_scope() as db:
        feedback = list(db.scalars(select(m.RoutingFeedback).where(m.RoutingFeedback.workflow_id == finished)))
        assert len(feedback) == len(tasks_of(db, finished))
        assert all(0.0 <= f.reward <= 1.0 and "quality_used" in f.components for f in feedback)
        policy = db.get(m.RoutingPolicy, feedback[0].policy_id)
        assert policy.algorithm == "linucb-disjoint" and policy.n_updates >= len(feedback)
        active = db.scalar(select(func.count()).select_from(m.RoutingPolicy).where(m.RoutingPolicy.is_active.is_(True)))
        assert active == 1


def test_transient_failures_are_retried_without_duplicate_experiments() -> None:
    workflow_id = make_workflow({"stages": ["experiment_design"], "faults": {"executor_fail_first": 1}})
    assert run_workflow(workflow_id) == "succeeded"
    with session_scope() as db:
        tasks = tasks_of(db, workflow_id)
        retried = [t for t in tasks.values() if t.retry_count > 0]
        # Two experiments run in parallel, so the injected fault can hit one or both.
        assert 1 <= len(retried) <= 2 and all(t.status == "succeeded" for t in retried)
        assert _events(db, workflow_id, "task.status")
        failures = db.scalar(
            select(func.count()).select_from(m.AgentMessage).where(
                m.AgentMessage.workflow_id == workflow_id, m.AgentMessage.type == "failure_notification"
            )
        )  # fmt: skip
        assert failures == len(retried)
        hashes = [r.run_hash for r in db.scalars(select(m.ExperimentRun).where(
            m.ExperimentRun.workflow_id == workflow_id, m.ExperimentRun.status == "succeeded"))]  # fmt: skip
        assert len(hashes) == len(set(hashes))


def test_a_failed_task_is_rerouted_to_another_agent() -> None:
    workflow_id = make_workflow(
        {
            "stages": ["evaluation"],
            "budget": {"optuna_trials": 0},
            "request_specialists": ["statistical_analysis_specialist"],
            "faults": {"agent_fails": {"agent": "@first", "category": "evaluation"}},
        }
    )
    assert run_workflow(workflow_id) == "succeeded"
    with session_scope() as db:
        task = tasks_of(db, workflow_id)["evaluation"]
        attempts = db.execute(
            select(m.AgentInstance.name, m.AgentExecution.status)
            .join(m.AgentExecution, m.AgentExecution.agent_instance_id == m.AgentInstance.id)
            .where(m.AgentExecution.task_id == task.id)
            .order_by(m.AgentExecution.attempt)
        ).all()
        assert attempts[0][1] == "failed" and attempts[-1][1] == "succeeded"
        assert attempts[0][0] != attempts[-1][0]


def test_retries_are_bounded_and_failure_blocks_dependants() -> None:
    workflow_id = make_workflow(
        {"stages": ["hypotheses"], "faults": {"agent_fails": {"agent": "*", "category": "research"}}}
    )
    assert run_workflow(workflow_id) == "failed"
    with session_scope() as db:
        tasks = tasks_of(db, workflow_id)
        assert tasks["research"].status == "failed" and tasks["research"].retry_count == tasks["research"].max_retries
        assert tasks["hypotheses"].status == "cancelled" and "dependency failed" in tasks["hypotheses"].error
        assert "research" in db.get_one(m.Workflow, workflow_id).error


def test_optional_task_failure_does_not_stop_the_workflow() -> None:
    workflow_id = make_workflow({"faults": {"agent_fails": {"agent": "*", "category": "optimization"}}})
    assert run_workflow(workflow_id) == "succeeded"
    with session_scope() as db:
        tasks = tasks_of(db, workflow_id)
        assert tasks["optimization"].status == "failed" and tasks["report"].status == "succeeded"


def test_pause_resume_and_cancel_at_checkpoints() -> None:
    workflow_id = make_workflow({"budget": {"optuna_trials": 0}})
    with session_scope() as db:
        db.get_one(m.Workflow, workflow_id).control = "pause"
    assert run_workflow(workflow_id) == "paused"
    with session_scope() as db:
        done_at_pause = sum(t.status == "succeeded" for t in tasks_of(db, workflow_id).values())
        assert 0 < done_at_pause < 5
    assert run_workflow(workflow_id) == "succeeded"  # resumes from persisted state
    with session_scope() as db:
        tasks = tasks_of(db, workflow_id)
        assert all(t.status == "succeeded" for t in tasks.values())
        executions = db.scalar(
            select(func.count()).select_from(m.AgentExecution).where(
                m.AgentExecution.task_id == tasks["charter"].id, m.AgentExecution.attempt > 0
            )
        )  # fmt: skip
        assert executions == 1  # completed work was not repeated

    cancelled = make_workflow()
    with session_scope() as db:
        db.get_one(m.Workflow, cancelled).control = "cancel"
    assert run_workflow(cancelled) == "cancelled"
    with session_scope() as db:
        statuses = {t.status for t in tasks_of(db, cancelled).values()}
        assert "cancelled" in statuses and "queued" not in statuses and "running" not in statuses


def test_ablation_flags_change_the_organisation() -> None:
    single = make_workflow({"features": {"single_agent": True, "review": False, "memory": False}, "routing": "static",
                            "stages": ["data_quality"]})  # fmt: skip
    assert run_workflow(single) == "succeeded"
    with session_scope() as db:
        names = set(db.scalars(select(m.AgentInstance.name).where(m.AgentInstance.workflow_id == single)))
        assert names == {"generalist"}
        assert tasks_of(db, single)["data_quality"].result["depth"] == "quick"
    no_review = make_workflow({"features": {"review": False}, "budget": {"optuna_trials": 0}})
    assert run_workflow(no_review) == "succeeded"
    with session_scope() as db:
        assert not [t for t in tasks_of(db, no_review).values() if t.category == "adversarial_review"]


def test_memory_from_one_workflow_changes_the_next() -> None:
    overrides = {
        "budget": {"optuna_trials": 0},
        "dataset": {"n_rows": 1200, "seed": 4242},
        "features": {"dynamic_agents": False},
    }
    first = make_workflow(overrides, preset="synthetic_imbalanced_nonlinear_leak")
    assert run_workflow(first) == "succeeded"
    with session_scope() as db:
        tasks = tasks_of(db, first)
        # The quick audit misses the leak; the reviewer finds it and forces a redesign.
        assert tasks["data_quality"].result["excluded_features"] == []
        assert "exclude_features:audit_score" in tasks["review"].result["required_actions"]
        assert tasks["r1_experiment_design"].result["baseline"]["excluded_features"] == ["audit_score"]
        project_id = db.get_one(m.Workflow, first).project_id
        first_runs = tracker.runs_used(db, first)
    from app.services.workflows import create_workflow

    with session_scope() as db:
        second = create_workflow(
            db,
            db.get_one(m.Project, project_id),
            {**overrides, "budget": {"max_hypotheses": 2, "optuna_trials": 0, "replication_splits": 3}},
        ).id
    assert run_workflow(second) == "succeeded"
    with session_scope() as db:
        audit = tasks_of(db, second)["data_quality"].result
        assert audit["excluded_features"] == ["audit_score"] and "memory_recall" in audit["checks_run"]
        assert tracker.runs_used(db, second) < first_runs


def test_celery_task_runs_a_workflow_in_eager_mode() -> None:
    """The Celery task body is exercised without a broker (task_always_eager)."""
    from app.orchestration.celery_app import celery_app, run_workflow_task

    celery_app.conf.task_always_eager = True
    try:
        workflow_id = make_workflow({"stages": ["research"]})
        assert run_workflow_task.delay(str(workflow_id)).get(timeout=60) == "succeeded"
    finally:
        celery_app.conf.task_always_eager = False
