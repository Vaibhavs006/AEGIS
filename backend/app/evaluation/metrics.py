"""Deterministic evaluation code: metric recomputation, interval estimates, calibration."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats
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

RANKING_METRICS = {"pr_auc", "roc_auc"}
MIN_CALIBRATION_SAMPLES = 30  # below this, calibration statistics are not reported


def compute_metrics(y_true: np.ndarray, y_score: np.ndarray, threshold: float) -> dict[str, float]:
    y_pred = (y_score >= threshold).astype(int)
    return {
        "pr_auc": float(average_precision_score(y_true, y_score)),
        "roc_auc": float(roc_auc_score(y_true, y_score)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        "mcc": float(matthews_corrcoef(y_true, y_pred)),
        "brier": float(brier_score_loss(y_true, np.clip(y_score, 0, 1))),
    }


def metric_value(name: str, y_true: np.ndarray, y_score: np.ndarray, threshold: float) -> float:
    if name == "pr_auc":
        return float(average_precision_score(y_true, y_score))
    if name == "roc_auc":
        return float(roc_auc_score(y_true, y_score))
    if name == "f1":
        return float(f1_score(y_true, (y_score >= threshold).astype(int), zero_division=0))
    raise ValueError(f"unsupported metric: {name}")


@dataclass(frozen=True)
class Interval:
    estimate: float
    low: float
    high: float
    method: str
    confidence: float
    p_positive: float | None = None  # share of resamples with a positive difference
    p_value: float | None = None
    n: int = 0


def paired_bootstrap_delta(
    y_true: np.ndarray,
    score_a: np.ndarray,
    score_b: np.ndarray,
    *,
    metric: str,
    threshold_a: float = 0.5,
    threshold_b: float = 0.5,
    n_boot: int = 1000,
    alpha: float = 0.05,
    seed: int = 0,
) -> Interval:
    """Percentile bootstrap for metric(a) - metric(b) on the same rows.

    Rows are resampled within each class so every resample contains both classes.
    """
    rng = np.random.default_rng(seed)
    pos, neg = np.flatnonzero(y_true == 1), np.flatnonzero(y_true == 0)
    point = metric_value(metric, y_true, score_a, threshold_a) - metric_value(metric, y_true, score_b, threshold_b)
    deltas = np.empty(n_boot)
    for i in range(n_boot):
        idx = np.concatenate([rng.choice(pos, len(pos)), rng.choice(neg, len(neg))])
        yt = y_true[idx]
        deltas[i] = metric_value(metric, yt, score_a[idx], threshold_a) - metric_value(
            metric, yt, score_b[idx], threshold_b
        )
    low, high = np.quantile(deltas, [alpha / 2, 1 - alpha / 2])
    return Interval(
        estimate=float(point),
        low=float(low),
        high=float(high),
        method=f"paired stratified bootstrap ({n_boot} resamples)",
        confidence=1 - alpha,
        p_positive=float((deltas > 0).mean()),
        n=len(y_true),
    )


def corrected_resampled_ttest(diffs: np.ndarray, *, n_train: int, n_test: int, alpha: float = 0.05) -> Interval:
    """Nadeau and Bengio (2003) corrected resampled t-test for repeated random splits.

    The variance of the mean difference is inflated by (1/k + n_test/n_train) to account
    for overlapping training sets.
    """
    k = len(diffs)
    if k < 2:
        raise ValueError("need at least two splits")
    mean = float(np.mean(diffs))
    var = float(np.var(diffs, ddof=1))
    se = float(np.sqrt((1 / k + n_test / n_train) * var))
    if se == 0.0:
        return Interval(mean, mean, mean, "corrected resampled t-test", 1 - alpha, None, 1.0, k)
    t_crit = float(stats.t.ppf(1 - alpha / 2, df=k - 1))
    p_value = float(2 * stats.t.sf(abs(mean / se), df=k - 1))
    return Interval(
        estimate=mean,
        low=mean - t_crit * se,
        high=mean + t_crit * se,
        method=f"corrected resampled t-test (k={k})",
        confidence=1 - alpha,
        p_value=p_value,
        n=k,
    )


def brier_score(confidence: np.ndarray, correct: np.ndarray) -> float:
    return float(np.mean((confidence - correct) ** 2))


def expected_calibration_error(confidence: np.ndarray, correct: np.ndarray, n_bins: int = 10) -> float:
    """Equal-width ECE: bin-weighted mean of |accuracy - confidence|."""
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins = np.clip(np.digitize(confidence, edges[1:-1]), 0, n_bins - 1)
    total = len(confidence)
    ece = 0.0
    for b in range(n_bins):
        mask = bins == b
        if mask.any():
            ece += mask.sum() / total * abs(correct[mask].mean() - confidence[mask].mean())
    return float(ece)


def calibration_summary(confidence: list[float], correct: list[bool]) -> dict[str, object]:
    n = len(confidence)
    if n < MIN_CALIBRATION_SAMPLES:
        return {
            "available": False,
            "n": n,
            "reason": f"needs at least {MIN_CALIBRATION_SAMPLES} labelled outcomes",
        }
    conf, corr = np.asarray(confidence, float), np.asarray(correct, float)
    return {
        "available": True,
        "n": n,
        "brier": brier_score(conf, corr),
        "ece": expected_calibration_error(conf, corr),
        "mean_confidence": float(conf.mean()),
        "accuracy": float(corr.mean()),
    }


def mean_ci(values: list[float], alpha: float = 0.05) -> dict[str, float | int | None]:
    """Mean with a t-interval. The interval is None when fewer than two values exist."""
    n = len(values)
    if n == 0:
        return {"mean": None, "low": None, "high": None, "n": 0}
    mean = float(np.mean(values))
    if n < 2:
        return {"mean": mean, "low": None, "high": None, "n": n}
    se = float(np.std(values, ddof=1) / np.sqrt(n))
    half = float(stats.t.ppf(1 - alpha / 2, df=n - 1)) * se
    return {"mean": mean, "low": mean - half, "high": mean + half, "n": n}
