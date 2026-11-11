from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select

from app.api.deps import Db, Limit, Offset, Run
from app.api.v1 import serializers as ser
from app.coordination import bus
from app.coordination.lifecycle import transition
from app.database import models as m
from app.database.base import session_scope, utcnow
from app.orchestration import runner
from app.schemas.api import (
    AgentsOut,
    ApprovalDecision,
    ArtifactOut,
    MessageOut,
    Page,
    RunOut,
    TaskGraphOut,
)
from app.schemas.enums import TERMINAL_TASK_STATES, ApprovalStatus, WorkflowControl, WorkflowStatus
from app.schemas.enums import TaskStatus as S

router = APIRouter(tags=["runs"])
TERMINAL_RUN = {WorkflowStatus.SUCCEEDED, WorkflowStatus.FAILED, WorkflowStatus.CANCELLED}
SSE_POLL_SECONDS = 0.5
SSE_HEARTBEAT_SECONDS = 15.0
# Events committed slightly out of order by parallel tasks are picked up by re-reading
# this many microseconds behind the newest delivered sequence number.
SSE_REORDER_WINDOW_US = 5_000_000


def _agent_names(db: Db, run: m.Workflow) -> dict[Any, str]:
    return dict(
        db.execute(select(m.AgentInstance.id, m.AgentInstance.name).where(m.AgentInstance.workflow_id == run.id)).all()
    )


@router.get("/runs", response_model=Page[RunOut])
def list_runs(db: Db, status: str | None = None, limit: Limit = 50, offset: Offset = 0) -> Page[RunOut]:
    """List workflow runs across projects, newest first."""
    stmt = select(m.Workflow)
    count = select(func.count()).select_from(m.Workflow)
    if status:
        stmt, count = stmt.where(m.Workflow.status == status), count.where(m.Workflow.status == status)
    rows = db.scalars(stmt.order_by(m.Workflow.created_at.desc()).limit(limit).offset(offset))
    return Page(items=[ser.run_out(db, r) for r in rows], total=db.scalar(count) or 0, limit=limit, offset=offset)


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run: Run, db: Db) -> RunOut:
    """Workflow status, configuration, charter, usage and summary."""
    return ser.run_out(db, run)


@router.post("/runs/{run_id}/pause", response_model=RunOut)
def pause(run: Run, db: Db) -> RunOut:
    """Request a pause. It takes effect at the next checkpoint between task batches."""
    if run.status != WorkflowStatus.RUNNING:
        raise HTTPException(409, f"run is {run.status}; only a running run can be paused")
    run.control = WorkflowControl.PAUSE
    bus.audit(db, actor="api", action="workflow.pause", allowed=True, workflow_id=run.id)
    bus.emit(db, run.id, "workflow.control", {"requested": "pause"})
    return ser.run_out(db, run)


@router.post("/runs/{run_id}/resume", response_model=RunOut)
def resume(run: Run, db: Db) -> RunOut:
    """Resume a paused workflow from its last checkpoint."""
    if run.status != WorkflowStatus.PAUSED:
        raise HTTPException(409, f"run is {run.status}; only a paused run can be resumed")
    run.control = WorkflowControl.NONE
    bus.audit(db, actor="api", action="workflow.resume", allowed=True, workflow_id=run.id)
    db.commit()
    runner.launch(run.id)
    return ser.run_out(db, run)


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
def cancel(run: Run, db: Db) -> RunOut:
    """Cancel a workflow. Running tasks finish their current step; nothing new starts."""
    if run.status in TERMINAL_RUN:
        raise HTTPException(409, f"run is already {run.status}")
    bus.audit(db, actor="api", action="workflow.cancel", allowed=True, workflow_id=run.id)
    if run.status == WorkflowStatus.RUNNING and runner.is_active(run.id):
        run.control = WorkflowControl.CANCEL
        bus.emit(db, run.id, "workflow.control", {"requested": "cancel"})
    else:
        for task in db.scalars(select(m.Task).where(m.Task.workflow_id == run.id)):
            if S(task.status) not in TERMINAL_TASK_STATES:
                if task.status == S.RUNNING:
                    transition(db, task, S.RETRYING, reason="interrupted")
                transition(db, task, S.CANCELLED, reason="workflow cancelled")
        run.status = WorkflowStatus.CANCELLED
        run.control = WorkflowControl.NONE
        run.finished_at = utcnow()
        bus.emit(db, run.id, "workflow.status", {"status": "cancelled"})
    return ser.run_out(db, run)


@router.get("/runs/{run_id}/tasks", response_model=TaskGraphOut)
def tasks(run: Run, db: Db) -> TaskGraphOut:
    """Task dependency graph with state, routing, retries and results."""
    rows = list(db.scalars(select(m.Task).where(m.Task.workflow_id == run.id).order_by(m.Task.created_at, m.Task.key)))
    agents = _agent_names(db, run)
    checkpoints = db.scalar(
        select(func.count()).select_from(m.WorkflowState).where(m.WorkflowState.workflow_id == run.id)
    )
    return TaskGraphOut(
        tasks=[ser.task_out(t, agents) for t in rows],
        edges=[{"source": d.key, "target": t.key} for t in rows for d in t.dependencies],
        checkpoints=checkpoints or 0,
    )


@router.get("/runs/{run_id}/agents", response_model=AgentsOut)
def agents(run: Run, db: Db, message_limit: Limit = 100) -> AgentsOut:
    """Agent hierarchy, responsibilities, execution statistics and recent messages."""
    instances = list(
        db.scalars(
            select(m.AgentInstance).where(m.AgentInstance.workflow_id == run.id).order_by(m.AgentInstance.created_at)
        )
    )
    task_rows = list(db.scalars(select(m.Task).where(m.Task.workflow_id == run.id).order_by(m.Task.created_at)))
    executions = list(db.scalars(select(m.AgentExecution).where(m.AgentExecution.workflow_id == run.id)))
    names = {i.id: i.name for i in instances}
    keys = {t.id: t.key for t in task_rows}
    messages = db.scalars(
        select(m.AgentMessage)
        .where(m.AgentMessage.workflow_id == run.id)
        .order_by(m.AgentMessage.created_at.desc())
        .limit(message_limit)
    )
    return AgentsOut(
        agents=[ser.agent_out(i, task_rows, executions) for i in instances],
        messages=[ser.message_out(msg, names, keys) for msg in messages],
        limits=run.config.get("limits", {}),
    )


@router.get("/runs/{run_id}/messages", response_model=Page[MessageOut])
def messages(run: Run, db: Db, type: str | None = None, limit: Limit = 100, offset: Offset = 0) -> Page[MessageOut]:
    stmt = select(m.AgentMessage).where(m.AgentMessage.workflow_id == run.id)
    if type:
        stmt = stmt.where(m.AgentMessage.type == type)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    names = _agent_names(db, run)
    keys = dict(db.execute(select(m.Task.id, m.Task.key).where(m.Task.workflow_id == run.id)).all())
    rows = db.scalars(stmt.order_by(m.AgentMessage.created_at.desc()).limit(limit).offset(offset))
    return Page(items=[ser.message_out(r, names, keys) for r in rows], total=total, limit=limit, offset=offset)


def _event_dict(event: m.WorkflowEvent) -> dict[str, Any]:
    return {"id": str(event.id), "seq": event.seq, "type": event.type, "payload": event.payload,
            "created_at": event.created_at.isoformat()}  # fmt: skip


@router.get("/runs/{run_id}/events/history")
def event_history(run: Run, db: Db, after: int = 0, limit: int = Query(500, ge=1, le=2000)) -> dict[str, Any]:
    """Past events, oldest first. Use `after` (a sequence number) to page forward."""
    rows = db.scalars(
        select(m.WorkflowEvent).where(m.WorkflowEvent.workflow_id == run.id, m.WorkflowEvent.seq > after)
        .order_by(m.WorkflowEvent.seq).limit(limit)
    )  # fmt: skip
    return {"events": [_event_dict(e) for e in rows]}


@router.get("/runs/{run_id}/events")
async def events(run_id: uuid.UUID, request: Request, after: int = 0) -> StreamingResponse:
    """Server-Sent Events stream of workflow updates.

    Each event has `id` (sequence number), `event` (type) and JSON `data`. Reconnect with
    `Last-Event-ID` or `?after=` to continue. The stream ends with an `end` event once the
    run reaches a terminal state.
    """
    with session_scope() as db:
        if db.get(m.Workflow, run_id) is None:
            raise HTTPException(404, f"run {run_id} not found")
    last = int(request.headers.get("last-event-id") or after)

    def poll(cursor: int, seen: set[str]) -> tuple[list[dict[str, Any]], str]:
        with session_scope() as db:
            rows = db.scalars(
                select(m.WorkflowEvent)
                .where(m.WorkflowEvent.workflow_id == run_id, m.WorkflowEvent.seq > cursor - SSE_REORDER_WINDOW_US)
                .order_by(m.WorkflowEvent.seq)
                .limit(500)
            )
            fresh = [_event_dict(e) for e in rows if str(e.id) not in seen]
            return fresh, str(db.get_one(m.Workflow, run_id).status)

    async def stream() -> AsyncIterator[str]:
        cursor = last
        seen: set[str] = set()
        idle = 0.0
        if cursor:
            # Events at or before the client's cursor were already delivered.
            old, _ = await asyncio.to_thread(poll, cursor, seen)
            seen.update(e["id"] for e in old if e["seq"] <= cursor)
        yield "retry: 2000\n\n"
        while not await request.is_disconnected():
            fresh, status = await asyncio.to_thread(poll, cursor, seen)
            for event in fresh:
                seen.add(event["id"])
                cursor = max(cursor, event["seq"])
                yield f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n"
            if fresh:
                idle = 0.0
            elif status in TERMINAL_RUN:
                yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
                return
            else:
                idle += SSE_POLL_SECONDS
                if idle >= SSE_HEARTBEAT_SECONDS:
                    idle = 0.0
                    yield ": heartbeat\n\n"
            await asyncio.sleep(SSE_POLL_SECONDS)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@router.get("/runs/{run_id}/experiments")
def experiments(run: Run, db: Db) -> dict[str, Any]:
    """Experiments with every run: configuration, metrics, verification and environment."""
    rows = list(
        db.scalars(select(m.Experiment).where(m.Experiment.workflow_id == run.id).order_by(m.Experiment.created_at))
    )
    hypotheses = dict(
        db.execute(select(m.Hypothesis.id, m.Hypothesis.key).where(m.Hypothesis.workflow_id == run.id)).all()
    )
    out = []
    for experiment in rows:
        runs = sorted(experiment.runs, key=lambda r: r.started_at)
        out.append(
            {
                "id": str(experiment.id),
                "key": experiment.key,
                "name": experiment.name,
                "kind": experiment.kind,
                "generation": experiment.generation,
                "hypothesis": hypotheses.get(experiment.hypothesis_id),
                "spec": experiment.spec,
                "search": experiment.search,
                "created_at": experiment.created_at.isoformat(),
                "runs": [
                    {
                        "id": str(r.id),
                        "status": r.status,
                        "seed": r.seed,
                        "split_seed": r.config.get("split_seed"),
                        "trial_number": r.trial_number,
                        "sampler": r.sampler,
                        "config": r.config,
                        "metrics": r.metrics,
                        "verified_metrics": r.verified_metrics,
                        "environment": r.environment,
                        "run_hash": r.run_hash,
                        "code_sha256": r.code_sha256,
                        "executor": r.executor,
                        "simulated": r.simulated,
                        "reused_from": str(r.reused_from_id) if r.reused_from_id else None,
                        "duration_s": r.duration_s,
                        "exit_code": r.exit_code,
                        "error": r.error,
                        "started_at": r.started_at.isoformat(),
                        "artifacts": [
                            ser.experiment_artifact_out(a, experiment.key).model_dump(mode="json") for a in r.artifacts
                        ],
                    }
                    for r in runs
                ],
            }
        )
    dataset = None
    project = db.get_one(m.Project, run.project_id)
    if project.dataset_id:
        row = db.get_one(m.Dataset, project.dataset_id)
        dataset = {"id": str(row.id), "name": row.name, "kind": row.kind, "checksum": row.checksum,
                   "target": row.target, "profile": row.profile, "generator": row.generator}  # fmt: skip
    evaluations = [
        {"task": t.key, "result": t.result}
        for t in db.scalars(
            select(m.Task).where(m.Task.workflow_id == run.id, m.Task.category.in_(["evaluation", "adversarial_review", "data_quality"]),
                                 m.Task.status == "succeeded").order_by(m.Task.finished_at)
        )
    ]  # fmt: skip
    return {
        "experiments": out,
        "dataset": dataset,
        "evaluations": evaluations,
        "allocation": run.config.get("allocation"),
        "budget": {"max_experiment_runs": run.config.get("limits", {}).get("max_experiment_runs"),
                   "used": sum(1 for e in rows for r in e.runs if r.reused_from_id is None)},
    }  # fmt: skip


@router.get("/runs/{run_id}/artifacts", response_model=list[ArtifactOut])
def artifacts(run: Run, db: Db, include_runs: bool = False) -> list[ArtifactOut]:
    """Generated deliverables; with `include_runs=true`, per-run experiment artifacts too."""
    out = [
        ser.generated_artifact_out(a)
        for a in db.scalars(
            select(m.GeneratedArtifact)
            .where(m.GeneratedArtifact.workflow_id == run.id)
            .order_by(m.GeneratedArtifact.created_at)
        )
    ]
    if include_runs:
        rows = db.execute(
            select(m.ExperimentArtifact, m.Experiment.key)
            .join(m.ExperimentRun, m.ExperimentRun.id == m.ExperimentArtifact.run_id)
            .join(m.Experiment, m.Experiment.id == m.ExperimentRun.experiment_id)
            .where(m.ExperimentRun.workflow_id == run.id, m.ExperimentRun.reused_from_id.is_(None))
            .order_by(m.ExperimentArtifact.created_at)
        ).all()
        out += [ser.experiment_artifact_out(a, key) for a, key in rows]
    return out


@router.get("/runs/{run_id}/evidence")
def evidence(run: Run, db: Db) -> dict[str, Any]:
    """Collected sources and the hypotheses they support or caution against."""
    sources = list(
        db.scalars(
            select(m.EvidenceSource)
            .where(m.EvidenceSource.workflow_id == run.id)
            .order_by(m.EvidenceSource.relevance.desc())
        )
    )
    hypotheses = list(
        db.scalars(select(m.Hypothesis).where(m.Hypothesis.workflow_id == run.id).order_by(m.Hypothesis.key))
    )
    research = db.scalar(
        select(m.Task).where(m.Task.workflow_id == run.id, m.Task.category == "research", m.Task.status == "succeeded")
    )
    experiments_by_h = {}
    for experiment in db.scalars(select(m.Experiment).where(m.Experiment.workflow_id == run.id)):
        if experiment.hypothesis_id:
            experiments_by_h.setdefault(experiment.hypothesis_id, []).append(experiment.key)
    return {
        "sources": [
            {"id": str(s.id), "ref": s.source_ref, "title": s.title, "citation": s.citation, "url": s.url,
             "provider": s.provider, "snippet": s.snippet, "quality": s.quality, "relevance": s.relevance,
             "retrieved_at": s.retrieved_at.isoformat(), "meta": s.meta}
            for s in sources
        ],
        "hypotheses": [
            {"id": str(h.id), "key": h.key, "statement": h.statement, "status": h.status,
             "independent_variable": h.independent_variable, "dependent_variable": h.dependent_variable,
             "comparison": h.comparison, "expected_outcome": h.expected_outcome, "confounders": h.confounders,
             "validation_strategy": h.validation_strategy, "verdict": h.verdict,
             "experiments": experiments_by_h.get(h.id, []),
             "evidence": [{"ref": link.evidence.source_ref, "title": link.evidence.title, "stance": link.stance}
                          for link in h.evidence_links]}
            for h in hypotheses
        ],
        "claims": (research.result or {}).get("evidence", []) if research else [],
        "limitations": (research.result or {}).get("limitations", []) if research else [],
    }  # fmt: skip


@router.get("/runs/{run_id}/approvals")
def approvals(run: Run, db: Db) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(m.ApprovalRequest).where(m.ApprovalRequest.workflow_id == run.id).order_by(m.ApprovalRequest.created_at)
    )
    return [
        {"id": str(a.id), "action": a.action, "reason": a.reason, "payload": a.payload, "status": a.status,
         "decided_by": a.decided_by, "created_at": a.created_at.isoformat()}
        for a in rows
    ]  # fmt: skip


@router.post("/approvals/{approval_id}/decision")
def decide(approval_id: uuid.UUID, body: ApprovalDecision, db: Db) -> dict[str, Any]:
    """Approve or deny an action that requires explicit authorisation."""
    approval = db.get(m.ApprovalRequest, approval_id)
    if approval is None:
        raise HTTPException(404, "approval request not found")
    if approval.status != ApprovalStatus.PENDING:
        raise HTTPException(409, f"already {approval.status}")
    approval.status = ApprovalStatus.APPROVED if body.approve else ApprovalStatus.DENIED
    approval.decided_by = body.decided_by
    approval.decided_at = utcnow()
    bus.audit(db, actor=body.decided_by, action=f"approval.{approval.status}", allowed=body.approve,
              workflow_id=approval.workflow_id, detail={"action": approval.action})  # fmt: skip
    task = db.get(m.Task, approval.task_id) if approval.task_id else None
    if task is not None and task.status == S.BLOCKED:
        transition(db, task, S.QUEUED)
    run = db.get_one(m.Workflow, approval.workflow_id)
    db.commit()
    if run.status == WorkflowStatus.PAUSED:
        runner.launch(run.id)
    return {"id": str(approval.id), "status": approval.status}


@router.get("/runs/{run_id}/audit")
def audit_log(run: Run, db: Db, limit: Limit = 200) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(m.AuditLog).where(m.AuditLog.workflow_id == run.id).order_by(m.AuditLog.created_at.desc()).limit(limit)
    )
    return [
        {
            "actor": a.actor,
            "action": a.action,
            "allowed": a.allowed,
            "detail": a.detail,
            "created_at": a.created_at.isoformat(),
        }
        for a in rows
    ]
