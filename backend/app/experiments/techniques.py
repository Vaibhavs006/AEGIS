"""Catalogue of techniques AEGIS can test. Maps a technique to an executable configuration."""

from __future__ import annotations

from typing import Any

BASELINE: dict[str, Any] = {
    "model": "logreg",
    "class_weight": None,
    "resampling": "none",
    "threshold": "default",
    "params": {"C": 1.0},
}

TECHNIQUES: dict[str, dict[str, Any]] = {
    "class_weighting": {
        "label": "Class-weighted logistic regression",
        "config": {"model": "logreg", "class_weight": "balanced", "params": {"C": 1.0}},
        "metric": "pr_auc",
        "variable": "class weighting in the loss (none vs inverse class frequency)",
        "expected": "higher minority recall; ranking quality (PR-AUC) similar or slightly higher",
        "confounders": ["regularisation strength interacts with class weights"],
    },
    "random_oversampling": {
        "label": "Random minority oversampling",
        "config": {"model": "logreg", "resampling": "oversample", "params": {"C": 1.0}},
        "metric": "pr_auc",
        "variable": "training-set class balance via minority oversampling",
        "expected": "PR-AUC at least as high as the baseline",
        "confounders": ["duplicated minority rows can cause overfitting", "resampling seed"],
    },
    "random_undersampling": {
        "label": "Random majority undersampling",
        "config": {"model": "logreg", "resampling": "undersample", "params": {"C": 1.0}},
        "metric": "pr_auc",
        "variable": "training-set class balance via majority undersampling",
        "expected": "PR-AUC similar to the baseline, with higher variance",
        "confounders": ["discarded majority rows reduce effective sample size", "resampling seed"],
    },
    "tree_ensembles": {
        "label": "Class-weighted random forest",
        "config": {
            "model": "random_forest",
            "class_weight": "balanced",
            "params": {"n_estimators": 200, "max_depth": None, "min_samples_leaf": 2},
        },
        "metric": "pr_auc",
        "variable": "model family (linear vs bagged trees)",
        "expected": "higher PR-AUC if the decision boundary is non-linear",
        "confounders": ["model capacity differs from the baseline", "forest random seed"],
    },
    "gradient_boosting": {
        "label": "Histogram gradient boosting",
        "config": {
            "model": "hist_gb",
            "class_weight": "balanced",
            "params": {"learning_rate": 0.1, "max_iter": 200, "max_leaf_nodes": 31},
        },
        "metric": "pr_auc",
        "variable": "model family (linear vs boosted trees)",
        "expected": "higher PR-AUC if the decision boundary is non-linear",
        "confounders": ["untuned boosting hyperparameters", "early stopping not used"],
    },
    "threshold_tuning": {
        "label": "Validation-tuned decision threshold",
        "config": {"model": "logreg", "threshold": "tuned", "params": {"C": 1.0}},
        "metric": "f1",
        "variable": "decision threshold (0.5 vs F1-optimal on validation)",
        "expected": "higher F1 with unchanged PR-AUC, since ranking is unaffected",
        "confounders": ["threshold chosen on a finite validation set may not transfer"],
    },
}

# Optuna search spaces per model family: name -> (kind, low, high, log)
SEARCH_SPACES: dict[str, dict[str, tuple[str, float, float, bool]]] = {
    "logreg": {"C": ("float", 1e-3, 1e2, True)},
    "random_forest": {
        "n_estimators": ("int", 50, 300, False),
        "max_depth": ("int", 3, 20, False),
        "min_samples_leaf": ("int", 1, 20, False),
    },
    "hist_gb": {
        "learning_rate": ("float", 0.01, 0.3, True),
        "max_iter": ("int", 50, 300, False),
        "max_leaf_nodes": ("int", 8, 63, False),
        "l2_regularization": ("float", 1e-3, 10.0, True),
    },
}
