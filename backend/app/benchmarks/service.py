"""API-facing benchmark service: catalogue, stored results, background launches."""

from __future__ import annotations

import subprocess
import sys
import threading
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.benchmarks import configs, report
from app.benchmarks.tasks import CATEGORIES, SUITE_NAME, SUITE_VERSION, describe, load_tasks
from app.config import REPO_ROOT, get_settings
from app.database import models as m

_process: subprocess.Popen[bytes] | None = None
_lock = threading.Lock()

LIMITATIONS = [
    "With the mock provider every reasoning step is rule-based, so the benchmark measures the "
    "coordination machinery (routing, memory, recovery, verification), not language-model reasoning.",
    "Tasks marked with the mock executor use simulated experiment metrics; only the code-execution "
    "category runs real code in the Docker sandbox.",
    "Ground truth is planted by construction. Differences between configurations show whether a "
    "component does its job on these tasks, not how the system performs on open research problems.",
    "Intervals are t-intervals over a small number of seeds and are wide; no significance is claimed.",
]


def is_running() -> bool:
    with _lock:
        return _process is not None and _process.poll() is None


def overview(db: Session) -> dict[str, Any]:
    tasks = load_tasks()
    runs = list(db.scalars(select(m.BenchmarkRun).order_by(m.BenchmarkRun.started_at)))
    batches: dict[str, list[m.BenchmarkRun]] = {}
    for run in runs:
        batches.setdefault(run.batch_id, []).append(run)
    return {
        "suite": {
            "name": SUITE_NAME,
            "version": SUITE_VERSION,
            "description": "Reproducible tasks with planted ground truth, run through the real orchestrator.",
            "task_count": len(tasks),
            "categories": {c: sum(1 for t in tasks if t.category == c) for c in CATEGORIES},
        },
        "tasks": [describe(t) for t in tasks],
        "configurations": [c.as_dict() for c in configs.SYSTEMS],
        "ablations": [c.as_dict() for c in configs.ABLATIONS],
        "metrics": configs.METRICS,
        "batches": [report.summarise_batch(batch_id, rows) for batch_id, rows in reversed(batches.items())],
        "running": is_running(),
        "limitations": LIMITATIONS,
        "reproduce": "make benchmark   # or: cd backend && python -m app.benchmarks.cli --seeds 0 1 2",
    }


def batch_detail(db: Session, batch_id: str) -> dict[str, Any] | None:
    rows = list(db.scalars(select(m.BenchmarkRun).where(m.BenchmarkRun.batch_id == batch_id)))
    if not rows:
        return None
    return {
        "batch_id": batch_id,
        "summary": report.summarise_batch(batch_id, rows),
        "runs": [
            {"configuration": r.configuration, "seed": r.seed, "status": r.status, "flags": r.flags,
             "metrics": r.metrics, "per_task": r.per_task, "environment": r.environment}
            for r in sorted(rows, key=lambda r: (r.configuration, r.seed))
        ],
    }  # fmt: skip


def start_background(
    seeds: list[int], configurations: list[str] | None, categories: list[str] | None
) -> dict[str, Any]:
    """Launch the benchmark CLI in a separate process (it uses its own scratch databases)."""
    global _process
    unknown = set(configurations or []) - set(configs.ALL)
    if unknown:
        raise ValueError(f"unknown configurations: {sorted(unknown)}")
    bad = set(categories or []) - set(CATEGORIES)
    if bad:
        raise ValueError(f"unknown categories: {sorted(bad)}")
    with _lock:
        if _process is not None and _process.poll() is None:
            raise RuntimeError("a benchmark batch is already running")
        command = [sys.executable, "-m", "app.benchmarks.cli", "--seeds", *map(str, seeds)]
        if configurations:
            command += ["--configurations", *configurations]
        if categories:
            command += ["--categories", *categories]
        log_path = get_settings().data_dir / "benchmark.log"
        with log_path.open("ab") as log_file:
            _process = subprocess.Popen(command, cwd=REPO_ROOT / "backend", stdout=log_file, stderr=subprocess.STDOUT)
    return {"started": True, "pid": _process.pid, "log": str(log_path), "seeds": seeds}
