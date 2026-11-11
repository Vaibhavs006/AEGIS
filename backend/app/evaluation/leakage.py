"""Target-leakage audit on the stored dataset. Pure functions over a DataFrame."""

from __future__ import annotations

import re
from typing import Literal

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import cross_val_predict
from sklearn.tree import DecisionTreeClassifier

from app.schemas.contracts import LeakageFinding, LeakageReport
from app.schemas.enums import Severity

# A single feature that separates the classes this well is treated as a leak until shown
# otherwise. Legitimate single features rarely exceed 0.9 AUC on noisy tabular problems.
SINGLE_FEATURE_AUC_CRITICAL = 0.95
SINGLE_FEATURE_AUC_MAJOR = 0.90
DUPLICATE_ROW_FRACTION_MAJOR = 0.005
CATEGORY_MIN_SUPPORT = 30
_NAME_HINT = re.compile(r"(target|label|outcome|post_|leak|result|future)", re.IGNORECASE)


def _auc(y: np.ndarray, x: np.ndarray) -> float:
    auc = float(roc_auc_score(y, x))
    return max(auc, 1 - auc)


def audit(frame: pd.DataFrame, target: str, depth: Literal["quick", "deep"]) -> LeakageReport:
    y = frame[target].to_numpy()
    features = frame.drop(columns=[target])
    numeric = features.select_dtypes(include="number")
    findings: list[LeakageFinding] = []
    checks = ["single_feature_auc", "target_copy", "name_hint"]

    for column in numeric.columns:
        values = numeric[column].fillna(numeric[column].median()).to_numpy()
        if np.unique(values).size < 2:
            continue
        auc = _auc(y, values)
        if np.array_equal(values, y):
            findings.append(
                LeakageFinding(
                    check="target_copy",
                    severity=Severity.CRITICAL,
                    feature=column,
                    detail="column is identical to the target",
                    statistic=1.0,
                )
            )
        elif auc >= SINGLE_FEATURE_AUC_MAJOR:
            critical = auc >= SINGLE_FEATURE_AUC_CRITICAL
            findings.append(
                LeakageFinding(
                    check="single_feature_auc",
                    severity=Severity.CRITICAL if critical else Severity.MAJOR,
                    feature=column,
                    detail=f"feature alone separates the classes (ROC-AUC {auc:.3f})",
                    statistic=auc,
                )
            )
    flagged = {f.feature for f in findings}
    for column in features.columns:
        if _NAME_HINT.search(str(column)) and column not in flagged:
            findings.append(
                LeakageFinding(
                    check="name_hint",
                    severity=Severity.MINOR,
                    feature=str(column),
                    detail="column name suggests it may be recorded after the outcome",
                )
            )

    if depth == "deep":
        checks += ["nonlinear_single_feature", "duplicate_rows", "pure_category", "id_like"]
        tree = DecisionTreeClassifier(max_depth=3, min_samples_leaf=20, random_state=0)
        for column in numeric.columns:
            if column in flagged:
                continue
            values = numeric[[column]].fillna(numeric[column].median())
            if values[column].nunique() < 2:
                continue
            proba = cross_val_predict(tree, values, y, cv=3, method="predict_proba")[:, 1]
            auc = float(roc_auc_score(y, proba))
            if auc >= SINGLE_FEATURE_AUC_CRITICAL:
                flagged.add(column)
                findings.append(
                    LeakageFinding(
                        check="nonlinear_single_feature",
                        severity=Severity.CRITICAL,
                        feature=column,
                        detail="a depth-3 tree on this feature alone separates the classes "
                        f"(cross-validated ROC-AUC {auc:.3f})",
                        statistic=auc,
                    )
                )
        dup_fraction = float(frame.duplicated(keep=False).mean())
        if dup_fraction > DUPLICATE_ROW_FRACTION_MAJOR:
            findings.append(
                LeakageFinding(
                    check="duplicate_rows",
                    severity=Severity.MAJOR,
                    detail=f"{dup_fraction:.1%} of rows have an exact duplicate; duplicates "
                    "can fall on both sides of a random split",
                    statistic=dup_fraction,
                )
            )
        for column in features.columns.difference(numeric.columns):
            grouped = frame.groupby(column)[target].agg(["mean", "count"])
            pure = grouped[(grouped["count"] >= CATEGORY_MIN_SUPPORT) & (grouped["mean"] >= 0.98)]
            if len(pure) and frame[target].mean() < 0.5:
                findings.append(
                    LeakageFinding(
                        check="pure_category",
                        severity=Severity.CRITICAL,
                        feature=str(column),
                        detail=f"category values {list(pure.index)[:3]} are almost always positive",
                        statistic=float(pure["mean"].max()),
                    )
                )
            if frame[column].nunique() == len(frame):
                findings.append(
                    LeakageFinding(
                        check="id_like",
                        severity=Severity.MINOR,
                        feature=str(column),
                        detail="column is unique per row and behaves like an identifier",
                    )
                )

    excluded = sorted({f.feature for f in findings if f.severity == Severity.CRITICAL and f.feature})
    return LeakageReport(depth=depth, findings=findings, excluded_features=excluded, checks_run=checks)
