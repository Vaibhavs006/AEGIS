"""Execution of a single task: routing, the attempt loop, bookkeeping and hand-off."""

from __future__ import annotations

import time
import uuid

import structlog
from sqlalchemy import select

from app.agents.runtime import SkillContext, TokenBudgetExceeded, Usage, run_skill
from app.coordination import bus
from app.coordination.lifecycle import transition
from app.database import models as m
from app.database.base import session_scope, utcnow
from app.experiments.tracker import BudgetExceeded, run_budget, runs_used
from app.orchestration.acceptance import evaluate_output, summarise
from app.providers.base import LLMProvider
from app.routing.router import select_agent
from app.schemas.enums import TERMINAL_TASK_STATES, AgentStatus, ExecutionStatus, MessageType
from app.schemas.enums import TaskStatus as S
from app.security.tools import ApprovalPending

log = structlog.get_logger(__name__)
# Failures that a retry cannot fix.
NON_RETRYABLE = (BudgetExceeded, TokenBudgetExceeded, PermissionError, NotImplementedError, LookupError)


class TaskRejected(RuntimeError):
    """The output failed its acceptance checks."""


def _root_agent(session, workflow_id: uuid.UUID) -> m.AgentInstance | None:
    return session.scalar(
        select(m.AgentInstance)
        .where(m.AgentInstance.workflow_id == workflow_id, m.AgentInstance.depth == 0)
        .order_by(m.AgentInstance.created_at)
    )


def execute_task(workflow_id: uuid.UUID, task_id: uuid.UUID, provider: LLMProvider) -> None:
    """Run a task to a terminal or blocked state. Safe to call again for the same task."""
    failed_agents: set[uuid.UUID] = set()
    while True:
        with session_scope() as session:
            workflow = session.get_one(m.Workflow, workflow_id)
            task = session.get_one(m.Task, task_id)
            if S(task.status) in TERMINAL_TASK_STATES:
                return
            budget_left = 1.0 - min(1.0, runs_used(session, workflow_id) / max(1, run_budget(workflow)))
            try:
                decision = select_agent(
                    session,
                    workflow,
                    task,
                    strategy=workflow.config.get("routing", "heuristic"),
                    budget_left=budget_left,
                    exclude=failed_agents,
                )
            except LookupError as exc:
                transition(session, task, S.RUNNING)
                transition(session, task, S.FAILED, reason=str(exc))
                return
            instance = decision.instance
            transition(session, task, S.RUNNING)
            task.assigned_agent_id = instance.id
            task.routing = {
                **{k: v for k, v in task.routing.items() if k == "post_processed"},
                "strategy": decision.strategy,
                "agent": instance.name,
                "attempt": task.retry_count + 1,
                **decision.detail,
            }
            instance.status = AgentStatus.BUSY
            execution = m.AgentExecution(
                workflow_id=workflow_id,
                task_id=task_id,
                agent_instance_id=instance.id,
                attempt=task.retry_count + 1,
            )
            session.add(execution)
            bus.send(
                session,
                workflow_id,
                MessageType.TASK_ASSIGNMENT,
                sender=_root_agent(session, workflow_id),
                recipient=instance,
                task=task,
                payload={"title": task.title, "routing": decision.strategy, "attempt": task.retry_count + 1},
            )
            session.flush()
            execution_id, instance_id = execution.id, instance.id

        usage = Usage()
        started = time.perf_counter()
        error: Exception | None = None
        blocked = False
        try:
            with session_scope() as session:
                workflow = session.get_one(m.Workflow, workflow_id)
                task = session.get_one(m.Task, task_id)
                instance = session.get_one(m.AgentInstance, instance_id)
                ctx = SkillContext(session, workflow, task, instance, provider, usage)
                output = run_skill(ctx)
                verdict = evaluate_output(ctx, output)
                if not verdict["passed"]:
                    failed = [k for k, ok in verdict["checks"].items() if not ok]
                    raise TaskRejected(f"acceptance checks failed: {failed}")
                # Re-read: the skill may have committed, expiring nothing but being explicit.
                task.result = output.model_dump(mode="json")
                task.evaluation = verdict
                task.error = None
                transition(session, task, S.SUCCEEDED)
                bus.send(
                    session,
                    workflow_id,
                    MessageType.RESULT_HANDOFF,
                    sender=instance,
                    recipient=_root_agent(session, workflow_id),
                    task=task,
                    payload=summarise(output),
                )
        except ApprovalPending as exc:
            blocked = True
            error = exc
        except Exception as exc:
            error = exc
            log.warning("task.attempt_failed", task_id=str(task_id), error=repr(exc))

        latency_ms = (time.perf_counter() - started) * 1000
        with session_scope() as session:
            task = session.get_one(m.Task, task_id)
            instance = session.get_one(m.AgentInstance, instance_id)
            execution = session.get_one(m.AgentExecution, execution_id)
            instance.status = AgentStatus.IDLE
            execution.finished_at = utcnow()
            execution.latency_ms = latency_ms
            execution.model = usage.model
            execution.llm_calls = usage.llm_calls
            execution.input_tokens = usage.input_tokens
            execution.output_tokens = usage.output_tokens
            execution.cost_usd = usage.cost_usd
            execution.tool_calls = usage.tool_calls
            execution.sandbox_seconds = usage.sandbox_seconds
            execution.confidence = usage.confidence
            if error is None:
                execution.status = ExecutionStatus.SUCCEEDED
                execution.output_valid = True
                return
            execution.status = ExecutionStatus.FAILED
            execution.output_valid = not isinstance(error, TaskRejected | ValueError | TypeError)
            execution.error = f"{type(error).__name__}: {error}"[:2000]
            if blocked:
                transition(session, task, S.BLOCKED, reason=f"awaiting approval for '{error}'")
                return
            retryable = not isinstance(error, NON_RETRYABLE) and task.retry_count < task.max_retries
            bus.send(
                session,
                task.workflow_id,
                MessageType.FAILURE_NOTIFICATION,
                sender=instance,
                recipient=_root_agent(session, task.workflow_id),
                task=task,
                payload={"error": execution.error[:500], "will_retry": retryable, "attempt": execution.attempt},
            )
            if not retryable:
                transition(session, task, S.FAILED, reason=execution.error)
                return
            task.retry_count += 1
            task.error = execution.error
            transition(session, task, S.RETRYING, reason=execution.error)
            failed_agents.add(instance_id)
