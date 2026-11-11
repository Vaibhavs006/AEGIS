"""Independent verification: recompute reported metrics from stored predictions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from app.database import models as m
from app.evaluation.metrics import compute_metrics

VERIFIED_KEYS = ("pr_auc", "roc_auc", "f1", "precision", "recall", "balanced_accuracy", "mcc", "brier")
DISCREPANCY_TOLERANCE = 1e-6


def artifact_path(run: m.ExperimentRun, name: str) -> Path:
    for artifact in run.artifacts:
        if artifact.name == name:
            return Path(artifact.path)
    raise FileNotFoundError(f"run {run.id} has no artifact '{name}'")


def load_predictions(run: m.ExperimentRun) -> pd.DataFrame:
    return pd.read_csv(artifact_path(run, "predictions.csv"))


def verify_run(run: m.ExperimentRun) -> tuple[dict[str, Any], float]:
    """Return (recomputed metrics per split, largest absolute difference from reported)."""
    predictions = load_predictions(run)
    threshold = float(run.metrics.get("threshold", 0.5))
    verified: dict[str, Any] = {}
    worst = 0.0
    for split in ("val", "test"):
        part = predictions[predictions["split"] == split]
        recomputed = compute_metrics(part["y_true"].to_numpy(), part["y_score"].to_numpy(), threshold)
        verified[split] = recomputed
        reported = run.metrics.get(split, {})
        for key in VERIFIED_KEYS:
            if key not in reported:
                worst = float("inf")
                continue
            worst = max(worst, abs(float(reported[key]) - recomputed[key]))
    return verified, worst
