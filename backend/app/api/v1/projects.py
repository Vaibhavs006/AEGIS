from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from app.api.deps import Db, Limit, Offset, ProjectDep
from app.api.v1.serializers import run_out
from app.coordination.bus import audit
from app.database import models as m
from app.orchestration import runner
from app.schemas.api import Page, ProjectCreate, ProjectOut, RunCreate, RunOut
from app.services.workflows import create_project, create_workflow

router = APIRouter(prefix="/projects", tags=["projects"])


def project_out(db: Db, project: m.Project) -> ProjectOut:
    runs = list(
        db.scalars(select(m.Workflow).where(m.Workflow.project_id == project.id).order_by(m.Workflow.created_at.desc()))
    )
    out = ProjectOut.model_validate(project)
    out.run_count = len(runs)
    out.latest_run = run_out(db, runs[0]) if runs else None
    return out


@router.post("", response_model=ProjectOut, status_code=201)
def create(body: ProjectCreate, db: Db) -> ProjectOut:
    """Create a research project."""
    if body.dataset_id is not None and db.get(m.Dataset, body.dataset_id) is None:
        raise HTTPException(422, "dataset_id does not exist")
    constraints: dict[str, Any] = dict(body.constraints)
    if body.dataset_preset:
        constraints["dataset_preset"] = body.dataset_preset
    project = create_project(
        db,
        name=body.name,
        objective=body.objective,
        constraints=constraints,
        budget=dict(body.budget),
        dataset_id=body.dataset_id,
    )
    return project_out(db, project)


@router.get("", response_model=Page[ProjectOut])
def list_projects(db: Db, limit: Limit = 50, offset: Offset = 0) -> Page[ProjectOut]:
    """List projects, newest first."""
    total = db.scalar(select(func.count()).select_from(m.Project)) or 0
    rows = db.scalars(select(m.Project).order_by(m.Project.created_at.desc()).limit(limit).offset(offset))
    return Page(items=[project_out(db, p) for p in rows], total=total, limit=limit, offset=offset)


@router.get("/{project_id}", response_model=ProjectOut)
def get(project: ProjectDep, db: Db) -> ProjectOut:
    return project_out(db, project)


@router.get("/{project_id}/runs", response_model=list[RunOut])
def project_runs(project: ProjectDep, db: Db) -> list[RunOut]:
    rows = db.scalars(
        select(m.Workflow).where(m.Workflow.project_id == project.id).order_by(m.Workflow.created_at.desc())
    )
    return [run_out(db, r) for r in rows]


@router.post("/{project_id}/runs", response_model=RunOut, status_code=202)
def start_run(project: ProjectDep, db: Db, body: RunCreate | None = None) -> RunOut:
    """Start an autonomous research workflow for the project."""
    body = body or RunCreate()
    overrides = body.model_dump(exclude_none=True)
    workflow = create_workflow(db, project, overrides)
    audit(db, actor="api", action="workflow.start", allowed=True, workflow_id=workflow.id, detail=overrides)
    db.commit()
    runner.launch(workflow.id)
    return run_out(db, workflow)
