"""Mock executor for automated tests.

It never runs the generated code. It writes metrics and predictions in the sandbox's output
format from a seeded simulation, and every result is flagged `simulated=True` so it can
never be mistaken for a measurement.
"""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    f1_score,
    matthews_corrcoef,
    precision_score,
    recall_score,
    roc_auc_score,
)

from app.execution.base import ExecutionRequest, ExecutionResult, Executor

# Separation between class score distributions per model family. Arbitrary test fixture
# values; they only need to be distinct and stable.
_SIGNAL = {"logreg": 1.2, "random_forest": 2.2, "hist_gb": 2.6}
_ROWS = {"train": 3000, "val": 1500, "test": 1500}


class MockExecutor(Executor):
    name = "mock"
    simulated = True

    def __init__(self, fail_keys: set[str] | None = None) -> None:
        self.fail_keys = fail_keys or set()
        self.calls = 0

    def available(self) -> tuple[bool, str]:
        return True, "mock"

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        self.calls += 1
        spec = request.spec
        request.output_dir.mkdir(parents=True, exist_ok=True)
        if spec.get("model") in self.fail_keys:
            return ExecutionResult(1, "", "simulated failure", 0.01, False, self.name, True)
        digest = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).digest()
        signal = _SIGNAL.get(spec.get("model", "logreg"), 1.0)
        signal += (digest[0] / 255 - 0.5) * 0.2
        if spec.get("class_weight") or spec.get("resampling", "none") != "none":
            signal += 0.1
        split_seed = int(spec.get("split_seed", 42))
        model_rng = np.random.default_rng(int.from_bytes(digest[:4], "big"))
        truth: dict[str, np.ndarray] = {}
        scores: dict[str, np.ndarray] = {}
        for offset, (split, rows) in enumerate(_ROWS.items()):
            # Labels depend only on the split seed, so runs share their evaluation rows.
            label_rng = np.random.default_rng(split_seed * 10 + offset)
            y = (label_rng.random(rows) < 0.08).astype(int)
            raw = model_rng.normal(0, 1, rows) + signal * y
            truth[split], scores[split] = y, 1 / (1 + np.exp(-(raw - signal / 2 - 1.5)))
        threshold = 0.5

        def measure(split: str) -> dict[str, float | int]:
            yt, ys = truth[split], scores[split]
            yp = (ys >= threshold).astype(int)
            return {
                "pr_auc": float(average_precision_score(yt, ys)),
                "roc_auc": float(roc_auc_score(yt, ys)),
                "f1": float(f1_score(yt, yp, zero_division=0)),
                "precision": float(precision_score(yt, yp, zero_division=0)),
                "recall": float(recall_score(yt, yp, zero_division=0)),
                "balanced_accuracy": float(balanced_accuracy_score(yt, yp)),
                "mcc": float(matthews_corrcoef(yt, yp)),
                "brier": float(brier_score_loss(yt, ys)),
                "n": len(yt),
                "positives": int(yt.sum()),
            }

        metrics: dict[str, object] = {s: measure(s) for s in _ROWS}
        metrics.update(
            threshold=threshold,
            fit_seconds=0.0,
            features_used=[],
            test_index_sha256=hashlib.sha256(str(split_seed).encode()).hexdigest(),
        )
        (request.output_dir / "metrics.json").write_text(json.dumps(metrics, indent=1))
        frames = [
            pd.DataFrame(
                {
                    "row": np.arange(_ROWS[s]) + (0 if s == "val" else 10_000),
                    "split": s,
                    "y_true": truth[s],
                    "y_score": scores[s],
                }
            )
            for s in ("val", "test")
        ]
        pd.concat(frames).to_csv(request.output_dir / "predictions.csv", index=False)
        (request.output_dir / "environment.json").write_text(
            json.dumps({"executor": "mock", "simulated": True, "seed": spec.get("seed", 0)})
        )
        return ExecutionResult(0, "ok (simulated)", "", 0.01, False, self.name, True)
