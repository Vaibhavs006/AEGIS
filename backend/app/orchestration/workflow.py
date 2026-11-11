"""Top-level workflow as a LangGraph state machine.

    intake -> dispatch -> supervise -+-> dispatch   (work remains)
                                     +-> finalize   (nothing left to run)
                                     +-> END        (paused or cancelled)

All durable state lives in the database, so every node is idempotent: running the graph
again for the same workflow resumes it. A checkpoint row is written after each loop.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal, TypedDict

import structlog
from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.coordination import bus
from app.coordination.graph import dependency_dead, dependency_satisfied, is_optional
from app.coordination.lifecycle import transition
from app.database import models as m
from app.database.base import session_scope, utcnow
from app.orchestration import commander, finalize
from app.orchestration.executor import execute_task
from app.providers.factory import get_provider
from app.schemas.enums import TERMINAL_TASK_STATES, WorkflowControl, WorkflowStatus
from app.schemas.enums import TaskCategory as C
from app.schemas.enums import TaskStatus as S

log = structlog.get_logger(__name__)


class RunState(TypedDict):
    workflow_id: str
    iteration: int
    next: Literal["dispatch", "finalize", "halt"]


def _workflow(session: Session, state: RunState) -> m.Workflow:
    return session.get_one(m.Workflow, uuid.UUID(state["workflow_id"]))


def ready_tasks(tasks: list[m.Task]) -> list[m.Task]:
    """Queued or retrying tasks whose dependencies are all satisfied, by priority."""
    ready = [
        t
        for t in tasks
        if t.status in (S.QUEUED, S.RETRYING)
        and all(dependency_satisfied(d.status, is_optional(d.category, d.input)) for d in t.dependencies)
    ]
    return sorted(ready, key=lambda t: (-t.priority, t.created_at, t.key))


def block_dead_tasks(session: Session, tasks: list[m.Task]) -> None:
    """A queued task whose dependency can never succeed is blocked, with the reason."""
    changed = True
    while changed:
        changed = False
        for task in tasks:
            if task.status != S.QUEUED:
                continue
            dead = [
                d.key
                for d in task.dependencies
                if dependency_dead(d.status, is_optional(d.category, d.input))
                or (d.status == S.BLOCKED and (d.error or "").startswith("dependency"))
            ]
            if dead:
                transition(session, task, S.BLOCKED, reason=f"dependency failed: {', '.join(dead)}")
                changed = True


def checkpoint(session: Session, workflow: m.Workflow, phase: str, iteration: int) -> None:
    tasks = commander.all_tasks(session, workflow)
    seq = session.scalar(
        select(func.coalesce(func.max(m.WorkflowState.seq), 0)).where(m.WorkflowState.workflow_id == workflow.id)
    )
    workflow.phase = phase
    session.add(
        m.WorkflowState(
            workflow_id=workflow.id,
            seq=int(seq or 0) + 1,
            phase=phase,
            state={
                "iteration": iteration,
                "tasks": {t.key: t.status for t in tasks},
                "allocation": workflow.config.get("allocation"),
            },
        )
    )


def intake(state: RunState) -> dict[str, Any]:
    with session_scope() as session:
        workflow = _workflow(session, state)
        commander.ensure_team(session, workflow)
        commander.bootstrap_tasks(session, workflow)
        # Tasks left running by an interrupted process are retried.
        for task in commander.all_tasks(session, workflow):
            if task.status == S.RUNNING:
                transition(session, task, S.RETRYING, reason="interrupted; resuming")
        checkpoint(session, workflow, "intake", state["iteration"])
    return {"next": "dispatch"}


def dispatch(state: RunState) -> dict[str, Any]:
    workflow_id = uuid.UUID(state["workflow_id"])
    with session_scope() as session:
        workflow = _workflow(session, state)
        parallel = max(1, int(commander.limits(workflow).get("max_parallel_tasks", 2)))
        batch = [t.id for t in ready_tasks(commander.all_tasks(session, workflow))[:parallel]]
        provider_name = workflow.config.get("provider")
    provider = get_provider(provider_name)
    if len(batch) == 1:
        execute_task(workflow_id, batch[0], provider)
    elif batch:
        with ThreadPoolExecutor(max_workers=len(batch), thread_name_prefix="aegis-task") as pool:
            for future in [pool.submit(execute_task, workflow_id, task_id, provider) for task_id in batch]:
                future.result()
    return {"iteration": state["iteration"] + 1}


def supervise(state: RunState) -> dict[str, Any]:
    """Commander checkpoint between batches: decisions, control signals, limits."""
    with session_scope() as session:
        workflow = _workflow(session, state)
        provider = get_provider(workflow.config.get("provider"))
        commander.post_process(session, workflow, provider)
        tasks = commander.all_tasks(session, workflow)
        block_dead_tasks(session, tasks)
        limits = commander.limits(workflow)

        if workflow.control == WorkflowControl.CANCEL:
            for task in tasks:
                if S(task.status) not in TERMINAL_TASK_STATES:
                    transition(session, task, S.CANCELLED, reason="workflow cancelled")
            workflow.status = WorkflowStatus.CANCELLED
            workflow.finished_at = utcnow()
            workflow.control = WorkflowControl.NONE
            bus.emit(session, workflow.id, "workflow.status", {"status": "cancelled"})
            checkpoint(session, workflow, "cancelled", state["iteration"])
            return {"next": "halt"}

        elapsed = (utcnow() - workflow.started_at).total_seconds() if workflow.started_at else 0.0
        runnable = ready_tasks(tasks)
        over_time = elapsed > float(limits.get("max_runtime_s", 1800))
        over_iterations = state["iteration"] > 4 * int(limits.get("max_tasks", 60))
        if runnable and (over_time or over_iterations):
            reason = "workflow runtime limit reached" if over_time else "iteration limit reached"
            for task in tasks:
                if task.status == S.QUEUED:
                    transition(session, task, S.CANCELLED, reason=reason)
            workflow.error = reason
            runnable = []

        if runnable and workflow.control == WorkflowControl.PAUSE:
            workflow.status = WorkflowStatus.PAUSED
            workflow.control = WorkflowControl.NONE
            bus.emit(session, workflow.id, "workflow.status", {"status": "paused"})
            checkpoint(session, workflow, "paused", state["iteration"])
            return {"next": "halt"}

        if not runnable:
            awaiting = [
                t.key for t in tasks if t.status == S.BLOCKED and (t.error or "").startswith("awaiting approval")
            ]
            if awaiting:
                workflow.status = WorkflowStatus.PAUSED
                bus.emit(session, workflow.id, "workflow.status", {"status": "paused", "awaiting_approval": awaiting})
                checkpoint(session, workflow, "awaiting_approval", state["iteration"])
                return {"next": "halt"}
        checkpoint(session, workflow, "running", state["iteration"])
        return {"next": "dispatch" if runnable else "finalize"}


def finish(state: RunState) -> dict[str, Any]:
    with session_scope() as session:
        workflow = _workflow(session, state)
        tasks = commander.all_tasks(session, workflow)
        for task in tasks:
            if task.status in (S.QUEUED, S.BLOCKED, S.RETRYING):
                transition(session, task, S.CANCELLED, reason=task.error or "not reached")
        failed = [t.key for t in tasks if t.status == S.FAILED and not is_optional(t.category, t.input)]
        reported = any(t.category == C.REPORTING and t.status == S.SUCCEEDED for t in tasks)
        workflow.finished_at = utcnow()
        partial = bool(workflow.config.get("stages")) and all(
            t.status == S.SUCCEEDED or is_optional(t.category, t.input) for t in tasks
        )
        if (reported or partial) and not failed:
            workflow.status = WorkflowStatus.SUCCEEDED
        else:
            workflow.status = WorkflowStatus.FAILED
            workflow.error = workflow.error or (
                f"tasks failed: {', '.join(failed)}" if failed else "the report was not produced"
            )
        session.flush()
        feedback = finalize.record_routing_feedback(session, workflow)
        workflow.usage = finalize.usage_summary(session, workflow)
        workflow.summary = {**finalize.build_summary(session, workflow), "routing_feedback": feedback}
        bus.emit(session, workflow.id, "workflow.status", {"status": workflow.status, "error": workflow.error})
        checkpoint(session, workflow, "finished", state["iteration"])
    return {"next": "halt"}


def build_graph() -> Any:
    graph = StateGraph(RunState)
    graph.add_node("intake", intake)
    graph.add_node("dispatch", dispatch)
    graph.add_node("supervise", supervise)
    graph.add_node("finalize", finish)
    graph.add_edge(START, "intake")
    graph.add_edge("intake", "dispatch")
    graph.add_edge("dispatch", "supervise")
    graph.add_conditional_edges(
        "supervise", lambda s: s["next"], {"dispatch": "dispatch", "finalize": "finalize", "halt": END}
    )
    graph.add_edge("finalize", END)
    return graph.compile()


def run_workflow(workflow_id: uuid.UUID) -> str:
    """Run or resume a workflow to completion, pause or cancellation. Returns its status."""
    with session_scope() as session:
        workflow = session.get_one(m.Workflow, workflow_id)
        if workflow.status in (WorkflowStatus.SUCCEEDED, WorkflowStatus.FAILED, WorkflowStatus.CANCELLED):
            return workflow.status
        workflow.status = WorkflowStatus.RUNNING
        workflow.started_at = workflow.started_at or utcnow()
        max_tasks = int(commander.limits(workflow).get("max_tasks", 60))
        bus.emit(session, workflow.id, "workflow.status", {"status": "running"})
    try:
        build_graph().invoke(
            {"workflow_id": str(workflow_id), "iteration": 0, "next": "dispatch"},
            config={"recursion_limit": 12 * max_tasks + 50},
        )
    except Exception as exc:
        log.exception("workflow.crashed", workflow_id=str(workflow_id))
        with session_scope() as session:
            workflow = session.get_one(m.Workflow, workflow_id)
            workflow.status = WorkflowStatus.FAILED
            workflow.error = f"orchestration error: {type(exc).__name__}: {exc}"[:2000]
            workflow.finished_at = utcnow()
            bus.emit(session, workflow.id, "workflow.status", {"status": "failed", "error": workflow.error})
        raise
    with session_scope() as session:
        return str(session.get_one(m.Workflow, workflow_id).status)
