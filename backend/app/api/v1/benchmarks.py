from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.api.deps import Db
from app.benchmarks import service
from app.schemas.api import BenchmarkStart

router = APIRouter(prefix="/benchmarks", tags=["benchmarks"])


@router.get("")
def benchmarks(db: Db) -> dict[str, Any]:
    """Benchmark suite, configurations and stored results of every batch."""
    return service.overview(db)


@router.get("/batches/{batch_id}")
def batch(batch_id: str, db: Db) -> dict[str, Any]:
    """Per-task results of one batch."""
    result = service.batch_detail(db, batch_id)
    if result is None:
        raise HTTPException(404, "batch not found")
    return result


@router.post("/runs", status_code=202)
def start(body: BenchmarkStart) -> dict[str, Any]:
    """Run the benchmark in the background. Results appear in GET /benchmarks."""
    try:
        return service.start_background(body.seeds, body.configurations, body.categories)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
