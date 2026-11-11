"""Benchmark task definitions, loaded from benchmark-suite/tasks/*.json."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import REPO_ROOT

TASK_DIR = REPO_ROOT / "benchmark-suite" / "tasks"
SUITE_NAME = "aegis-core"
SUITE_VERSION = "1.0"
CATEGORIES = [
    "planning",
    "research_retrieval",
    "task_delegation",
    "experiment_design",
    "code_execution",
    "result_evaluation",
    "failure_recovery",
    "evidence_verification",
    "repeated_tasks",
]


class BenchmarkTask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    category: Literal[
        "planning", "research_retrieval", "task_delegation", "experiment_design", "code_execution",
        "result_evaluation", "failure_recovery", "evidence_verification", "repeated_tasks",
    ]  # fmt: skip
    title: str
    description: str
    objective: str = "Investigate approaches for classification on a highly imbalanced dataset."
    # Which pipeline stages to run: a list of plan task keys, or "full" for the whole plan.
    stages: list[str] | Literal["full"] = "full"
    dataset: dict[str, Any] = Field(default_factory=lambda: {"preset": "synthetic_imbalanced", "n_rows": 1500})
    budget: dict[str, int] = Field(default_factory=dict)
    limits: dict[str, int] = Field(default_factory=dict)
    executor: Literal["mock", "docker"] = "mock"
    faults: dict[str, Any] = Field(default_factory=dict)
    request_specialists: list[str] = Field(default_factory=list)
    episodes: int = Field(1, ge=1, le=2)
    grader: str
    expect: dict[str, Any] = Field(default_factory=dict)
    injected_faults: int = 0


@lru_cache
def load_tasks() -> list[BenchmarkTask]:
    tasks: list[BenchmarkTask] = []
    for path in sorted(TASK_DIR.glob("*.json")):
        for raw in json.loads(path.read_text()):
            tasks.append(BenchmarkTask.model_validate(raw))
    ids = [t.id for t in tasks]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise ValueError(f"duplicate benchmark task ids: {sorted(duplicates)}")
    return tasks


def describe(task: BenchmarkTask) -> dict[str, Any]:
    return {
        "id": task.id,
        "category": task.category,
        "title": task.title,
        "description": task.description,
        "grader": task.grader,
        "executor": task.executor,
        "episodes": task.episodes,
        "faults": task.faults,
        "dataset": task.dataset,
        "expect": task.expect,
    }
