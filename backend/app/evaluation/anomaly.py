"""Failure and anomaly detection over agent executions.

Rules always run. An Isolation Forest is added once enough history exists; before that
the module says so instead of producing scores.
"""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import models as m
from app.schemas.enums import ExecutionStatus

MIN_HISTORY_FOR_MODEL = 50
LATENCY_Z_THRESHOLD = 3.0
MIN_HISTORY_FOR_Z = 8
REPEATED_FAILURES = 2
CONTAMINATION = 0.05
FEATURES = ("latency_ms", "input_tokens", "output_tokens", "tool_calls", "sandbox_seconds", "attempt")


def _vector(execution: m.AgentExecution) -> list[float]:
    return [float(getattr(execution, name) or 0.0) for name in FEATURES]


def detect(session: Session, workflow_id: uuid.UUID) -> dict[str, Any]:
    """Return rule findings and, when history allows, model-based outliers."""
    rows = session.execute(
        select(m.AgentExecution, m.Task.category, m.Task.key, m.Task.timeout_s)
        .join(m.Task, m.Task.id == m.AgentExecution.task_id)
        .where(m.AgentExecution.attempt > 0, m.AgentExecution.status != ExecutionStatus.RUNNING)
    ).all()
    current = [(e, cat, key, timeout) for e, cat, key, timeout in rows if e.workflow_id == workflow_id]
    history: dict[str, list[float]] = {}
    for execution, category, _, _ in rows:
        if execution.workflow_id != workflow_id and execution.status == ExecutionStatus.SUCCEEDED:
            history.setdefault(category, []).append(execution.latency_ms)
    findings: list[dict[str, Any]] = []
    failures: dict[str, int] = {}
    for execution, category, key, timeout in current:
        if execution.status == ExecutionStatus.FAILED:
            failures[key] = failures.get(key, 0) + 1
        if execution.latency_ms > timeout * 1000:
            findings.append({"rule": "exceeded_timeout", "task": key, "latency_ms": execution.latency_ms})
        past = history.get(category, [])
        if len(past) >= MIN_HISTORY_FOR_Z and np.std(past) > 0:
            z = (execution.latency_ms - np.mean(past)) / np.std(past)
            if z > LATENCY_Z_THRESHOLD:
                findings.append({"rule": "latency_outlier", "task": key, "z": float(z)})
    for key, count in failures.items():
        if count >= REPEATED_FAILURES:
            findings.append({"rule": "repeated_failure", "task": key, "failures": count})

    reference = [e for e, _, _, _ in rows if e.workflow_id != workflow_id]
    if len(reference) < MIN_HISTORY_FOR_MODEL or not current:
        model = {
            "available": False,
            "reason": f"{len(reference)} historical executions; Isolation Forest needs {MIN_HISTORY_FOR_MODEL}",
        }
    else:
        forest = IsolationForest(n_estimators=100, contamination=CONTAMINATION, random_state=0)
        forest.fit(np.log1p(np.asarray([_vector(e) for e in reference])))
        matrix = np.log1p(np.asarray([_vector(e) for e, _, _, _ in current]))
        scores = forest.score_samples(matrix)
        labels = forest.predict(matrix)
        model = {
            "available": True,
            "trained_on": len(reference),
            "outliers": [
                {"task": key, "score": float(score)}
                for (_, _, key, _), score, label in zip(current, scores, labels, strict=True)
                if label == -1
            ],
        }
    return {"rules": findings, "isolation_forest": model}
