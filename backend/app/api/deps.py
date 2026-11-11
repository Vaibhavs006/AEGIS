from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import models as m
from app.database.base import get_db

Db = Annotated[Session, Depends(get_db)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


def get_run(run_id: uuid.UUID, db: Db) -> m.Workflow:
    run = db.get(m.Workflow, run_id)
    if run is None:
        raise HTTPException(404, f"run {run_id} not found")
    return run


def get_project(project_id: uuid.UUID, db: Db) -> m.Project:
    project = db.get(m.Project, project_id)
    if project is None:
        raise HTTPException(404, f"project {project_id} not found")
    return project


Run = Annotated[m.Workflow, Depends(get_run)]
ProjectDep = Annotated[m.Project, Depends(get_project)]
