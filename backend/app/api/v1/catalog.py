from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.agents.definitions import SPECIALIST_TEMPLATES
from app.agents.tools import REGISTRY
from app.api.deps import Db, Limit, Offset
from app.config import get_settings
from app.database import models as m
from app.evaluation.reliability import agent_reliability
from app.execution.factory import get_executor
from app.experiments import datasets
from app.memory import store
from app.routing import router as routing
from app.routing.reward import W_COST, W_LATENCY, W_QUALITY, W_SUCCESS
from app.schemas.enums import MemoryKind, MemoryStatus

router = APIRouter()
TEXT_PREVIEW_BYTES = 400_000


def _dataset(row: m.Dataset) -> dict[str, Any]:
    return {"id": str(row.id), "name": row.name, "kind": row.kind, "checksum": row.checksum, "target": row.target,
            "n_rows": row.n_rows, "n_features": row.n_features, "profile": row.profile, "generator": row.generator,
            "created_at": row.created_at.isoformat()}  # fmt: skip


@router.get("/datasets", tags=["datasets"])
def list_datasets(db: Db) -> dict[str, Any]:
    """Stored datasets and the synthetic presets that can be generated."""
    rows = db.scalars(select(m.Dataset).order_by(m.Dataset.created_at.desc()))
    return {"datasets": [_dataset(r) for r in rows], "presets": datasets.PRESETS}


@router.post("/datasets/upload", status_code=201, tags=["datasets"])
async def upload_dataset(
    db: Db,
    file: Annotated[UploadFile, File(description="CSV with a binary 0/1 target column")],
    target: Annotated[str, Form(min_length=1, max_length=100)],
    name: Annotated[str | None, Form(max_length=200)] = None,
) -> dict[str, Any]:
    """Upload a CSV dataset. Contents are validated and stored read-only."""
    content = await file.read(datasets.MAX_UPLOAD_BYTES + 1)
    try:
        row = datasets.ingest_csv(db, content, name=name or (file.filename or "uploaded dataset"), target=target)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _dataset(row)


@router.get("/memory", tags=["memory"])
def memory(
    db: Db,
    query: str | None = Query(None, max_length=500),
    kind: MemoryKind | None = None,
    include_archived: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """Browse organisational memory, or search it by similarity when `query` is given."""

    def item(row: m.MemoryItem, score: float | None = None, similarity: float | None = None) -> dict[str, Any]:
        return {"id": str(row.id), "kind": row.kind, "title": row.title, "content": row.content, "meta": row.meta,
                "tags": row.tags, "version": row.version, "status": row.status, "source": row.source,
                "source_quality": row.source_quality, "access_count": row.access_count, "embedder": row.embedder,
                "supersedes_id": str(row.supersedes_id) if row.supersedes_id else None,
                "workflow_id": str(row.workflow_id) if row.workflow_id else None,
                "project_id": str(row.project_id) if row.project_id else None,
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                "created_at": row.created_at.isoformat(), "score": score, "similarity": similarity}  # fmt: skip

    counts = dict(
        db.execute(
            select(m.MemoryItem.kind, func.count())
            .where(m.MemoryItem.status == MemoryStatus.ACTIVE)
            .group_by(m.MemoryItem.kind)
        ).all()
    )
    if query:
        hits = store.search(db, query, kinds=[kind] if kind else None, k=limit, touch=False)
        return {"items": [item(h.item, h.score, h.similarity) for h in hits], "total": len(hits), "counts": counts,
                "mode": "search", "weights": {"similarity": store.W_SIMILARITY, "source_quality": store.W_SOURCE_QUALITY,
                                              "recency": store.W_RECENCY, "project": store.W_PROJECT}}  # fmt: skip
    stmt = select(m.MemoryItem)
    if kind:
        stmt = stmt.where(m.MemoryItem.kind == kind)
    if not include_archived:
        stmt = stmt.where(m.MemoryItem.status == MemoryStatus.ACTIVE)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(m.MemoryItem.created_at.desc()).limit(limit).offset(offset))
    return {"items": [item(r) for r in rows], "total": total, "counts": counts, "mode": "browse"}


def _safe_path(raw: str) -> Path:
    """Resolve an artifact path and refuse anything outside the artifact store."""
    root = get_settings().artifacts_dir.resolve()
    path = Path(raw).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, "artifact file not found")
    return path


def _content(path: Path, media_type: str) -> dict[str, Any]:
    if media_type == "application/zip" or path.stat().st_size > TEXT_PREVIEW_BYTES:
        return {"text": None, "truncated": True, "media_type": media_type}
    return {"text": path.read_text(errors="replace"), "truncated": False, "media_type": media_type}


@router.get("/artifacts/generated/{artifact_id}/download", tags=["artifacts"])
def download_generated(artifact_id: uuid.UUID, db: Db) -> FileResponse:
    artifact = db.get(m.GeneratedArtifact, artifact_id)
    if artifact is None:
        raise HTTPException(404, "artifact not found")
    return FileResponse(_safe_path(artifact.path), media_type=artifact.media_type, filename=artifact.name)


@router.get("/artifacts/generated/{artifact_id}/content", tags=["artifacts"])
def content_generated(artifact_id: uuid.UUID, db: Db) -> dict[str, Any]:
    """Text content of a generated artifact (reports, charts, summaries)."""
    artifact = db.get(m.GeneratedArtifact, artifact_id)
    if artifact is None:
        raise HTTPException(404, "artifact not found")
    return {"name": artifact.name, "kind": artifact.kind, **_content(_safe_path(artifact.path), artifact.media_type)}


@router.get("/artifacts/experiment/{artifact_id}/download", tags=["artifacts"])
def download_experiment(artifact_id: uuid.UUID, db: Db) -> FileResponse:
    artifact = db.get(m.ExperimentArtifact, artifact_id)
    if artifact is None:
        raise HTTPException(404, "artifact not found")
    return FileResponse(_safe_path(artifact.path), filename=artifact.name)


@router.get("/artifacts/experiment/{artifact_id}/content", tags=["artifacts"])
def content_experiment(artifact_id: uuid.UUID, db: Db) -> dict[str, Any]:
    """Text content of an experiment artifact (generated code, logs, metrics)."""
    artifact = db.get(m.ExperimentArtifact, artifact_id)
    if artifact is None:
        raise HTTPException(404, "artifact not found")
    return {"name": artifact.name, "kind": artifact.kind, **_content(_safe_path(artifact.path), "text/plain")}


@router.get("/overview", tags=["overview"])
def overview(db: Db) -> dict[str, Any]:
    """Dashboard aggregates computed from stored workflows. Nothing here is seeded."""
    by_status = dict(db.execute(select(m.Workflow.status, func.count()).group_by(m.Workflow.status)).all())
    task_status = dict(db.execute(select(m.Task.status, func.count()).group_by(m.Task.status)).all())
    finished_tasks = sum(task_status.get(s, 0) for s in ("succeeded", "failed", "cancelled"))
    active = list(db.scalars(select(m.Workflow.id).where(m.Workflow.status.in_(["running", "paused"]))))
    busy = (
        db.scalar(
            select(func.count(func.distinct(m.Task.assigned_agent_id))).where(
                m.Task.status == "running", m.Task.workflow_id.in_(active)
            )
        )
        if active
        else 0
    )
    usage = db.execute(
        select(
            func.coalesce(func.sum(m.AgentExecution.llm_calls), 0),
            func.coalesce(func.sum(m.AgentExecution.input_tokens + m.AgentExecution.output_tokens), 0),
            func.coalesce(func.sum(m.AgentExecution.cost_usd), 0.0),
            func.coalesce(func.sum(m.AgentExecution.sandbox_seconds), 0.0),
        )
    ).one()
    runs = db.execute(
        select(func.count(), func.coalesce(func.sum(m.ExperimentRun.duration_s), 0.0)).where(
            m.ExperimentRun.reused_from_id.is_(None)
        )
    ).one()
    simulated = (
        db.scalar(select(func.count()).select_from(m.ExperimentRun).where(m.ExperimentRun.simulated.is_(True))) or 0
    )
    recent = db.scalars(select(m.Workflow).order_by(m.Workflow.created_at.desc()).limit(8))
    projects = dict(db.execute(select(m.Project.id, m.Project.name)).all())
    policy, _ = routing.load_policy(db)
    return {
        "projects": db.scalar(select(func.count()).select_from(m.Project)) or 0,
        "demo_projects": db.scalar(select(func.count()).select_from(m.Project).where(m.Project.is_demo.is_(True))) or 0,
        "workflows": {"total": sum(by_status.values()), **{s: by_status.get(s, 0) for s in ("pending", "running", "paused", "succeeded", "failed", "cancelled")}},
        "tasks": {"total": sum(task_status.values()), "by_status": task_status,
                  "completion_rate": (task_status.get("succeeded", 0) / finished_tasks) if finished_tasks else None},
        "agents": {"active": busy or 0, "instances": db.scalar(select(func.count()).select_from(m.AgentInstance)) or 0,
                   "definitions": db.scalar(select(func.count()).select_from(m.AgentDefinition)) or 0},
        "experiments": {"experiments": db.scalar(select(func.count()).select_from(m.Experiment)) or 0,
                        "sandbox_runs": int(runs[0]), "sandbox_seconds": float(runs[1]), "simulated_runs": int(simulated)},
        "resources": {"llm_calls": int(usage[0]), "tokens": int(usage[1]), "cost_usd": float(usage[2]),
                      "agent_sandbox_seconds": float(usage[3])},
        "memory_items": db.scalar(select(func.count()).select_from(m.MemoryItem).where(m.MemoryItem.status == MemoryStatus.ACTIVE)) or 0,
        "routing_policy_version": policy.version if policy else None,
        "latest_runs": [
            {"id": str(w.id), "project_id": str(w.project_id), "project": projects.get(w.project_id), "status": w.status,
             "phase": w.phase, "headline": w.summary.get("headline"), "final_review_verdict": w.summary.get("final_review_verdict"),
             "error": w.error, "created_at": w.created_at.isoformat(),
             "finished_at": w.finished_at.isoformat() if w.finished_at else None,
             "wall_seconds": w.usage.get("wall_seconds"), "executor": w.config.get("executor"),
             "provider": w.config.get("provider")}
            for w in recent
        ],
    }  # fmt: skip


@router.get("/routing", tags=["intelligence"])
def routing_state(db: Db) -> dict[str, Any]:
    """Learned routing policy, its versions, and verified feedback per agent and category."""
    policy, bandit = routing.load_policy(db)
    versions = db.scalars(select(m.RoutingPolicy).order_by(m.RoutingPolicy.version.desc()).limit(20))
    stats = db.execute(
        select(m.RoutingFeedback.task_category, m.RoutingFeedback.agent_name, m.RoutingFeedback.strategy, func.count(),
               func.avg(m.RoutingFeedback.reward))
        .group_by(m.RoutingFeedback.task_category, m.RoutingFeedback.agent_name, m.RoutingFeedback.strategy)
        .order_by(m.RoutingFeedback.task_category, m.RoutingFeedback.agent_name)
    ).all()  # fmt: skip
    return {
        "policy": {"name": policy.name, "version": policy.version, "algorithm": policy.algorithm, "params": policy.params,
                   "n_updates": policy.n_updates, "pulls": bandit.pulls} if policy else None,
        "versions": [{"version": v.version, "n_updates": v.n_updates, "is_active": v.is_active,
                      "created_at": v.created_at.isoformat()} for v in versions],
        "feedback": [{"category": c, "agent": a, "strategy": s, "n": n, "mean_reward": float(r)} for c, a, s, n, r in stats],
        "reward": {"formula": "clip(w_success*success + w_quality*quality - w_latency*latency_term - w_cost*cost_term, 0, 1)",
                   "weights": {"success": W_SUCCESS, "quality": W_QUALITY, "latency": W_LATENCY, "cost": W_COST}},
        "cold_start_threshold": routing.MIN_CATEGORY_FEEDBACK,
        "feature_names": routing.FEATURE_NAMES,
    }  # fmt: skip


@router.get("/agents/reliability", tags=["intelligence"])
def reliability(db: Db) -> list[dict[str, Any]]:
    """Empirical reliability per agent definition; calibration only with enough labels."""
    return agent_reliability(db)


@router.get("/system", tags=["system"])
def system() -> dict[str, Any]:
    """Runtime configuration that is safe to display. Secrets are never returned."""
    settings = get_settings()
    ok, detail = get_executor().available()
    return {
        "environment": settings.env,
        "llm_provider": settings.llm_provider,
        "anthropic_key_configured": bool(settings.anthropic_api_key),
        "models": {t: settings.model_for(t) for t in ("planning", "research", "specialist", "evaluation", "review")},
        "executor": settings.executor,
        "sandbox": {"available": ok, "detail": detail if not ok else "ready", "policy": settings.sandbox.model_dump()},
        "execution_mode": settings.execution_mode,
        "database": settings.database_url.split(":", 1)[0],
        "embedding_provider": settings.embedding_provider,
        "research_provider": settings.research_provider,
        "limits": settings.limits.model_dump(),
        "tools": REGISTRY.describe(),
        "specialist_templates": [
            {"template": name, "role": t["role"], "objective": t["objective"], "tools": t["allowed_tools"],
             "capabilities": [str(c.value) for c in t["capabilities"]], "parameters": t["parameters"]}
            for name, t in SPECIALIST_TEMPLATES.items()
        ],
    }  # fmt: skip
