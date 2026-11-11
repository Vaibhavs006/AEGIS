"""Dataset generation, ingestion and profiling. Datasets are immutable and content-addressed."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.datasets import make_classification
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import models as m
from app.schemas.enums import DatasetKind
from app.security.sanitize import safe_identifier

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_UPLOAD_COLUMNS = 500

PRESETS: dict[str, dict[str, Any]] = {
    "synthetic_imbalanced": {
        "description": "Synthetic binary classification, about 3% positives, non-linear "
        "class structure, a categorical column and 1% missing values.",
        "n_rows": 6000,
        "positive_rate": 0.03,
        "leaky": False,
    },
    "synthetic_imbalanced_leaky": {
        "description": "Same generator with a planted leak: a column derived from the target "
        "and a small share of duplicated rows. Used to exercise the leakage audit.",
        "n_rows": 6000,
        "positive_rate": 0.03,
        "leaky": True,
    },
    "synthetic_imbalanced_nonlinear_leak": {
        "description": "Same generator with a planted non-monotonic leak: a column whose "
        "magnitude, not its sign, reveals the target. Linear single-feature checks miss it.",
        "n_rows": 6000,
        "positive_rate": 0.03,
        "leaky": False,
        "nonlinear_leak": True,
    },
}


def generate_frame(preset: str, seed: int, n_rows: int | None = None) -> pd.DataFrame:
    """Build a reproducible synthetic dataset. Nothing here models a real population."""
    cfg = PRESETS[preset]
    rows = int(n_rows or cfg["n_rows"])
    rng = np.random.default_rng(seed)
    features, target = make_classification(
        n_samples=rows,
        n_features=14,
        n_informative=6,
        n_redundant=3,
        n_repeated=0,
        n_clusters_per_class=3,
        weights=[1 - cfg["positive_rate"]],
        flip_y=0.01,
        class_sep=0.9,
        random_state=seed,
    )
    frame = pd.DataFrame(features, columns=[f"x{i:02d}" for i in range(features.shape[1])])
    # Weakly informative categorical column.
    probs = np.where(target[:, None] == 1, [0.5, 0.3, 0.2], [0.3, 0.35, 0.35])
    frame["segment"] = [rng.choice(["a", "b", "c"], p=p) for p in probs]
    for column in ("x03", "x09"):
        frame.loc[rng.random(rows) < 0.01, column] = np.nan
    if cfg["leaky"]:
        # Recorded after the outcome: agrees with the target except for 2% noise.
        noise = rng.random(rows) < 0.02
        frame["post_outcome_flag"] = np.where(noise, 1 - target, target)
    if cfg.get("nonlinear_leak"):
        sign = rng.choice([-1.0, 1.0], size=rows)
        frame["audit_score"] = np.where(target == 1, sign * 3.0, 0.0) + rng.normal(0, 0.4, rows)
    frame["target"] = target
    if cfg["leaky"]:
        duplicates = frame.sample(frac=0.02, random_state=seed)
        frame = pd.concat([frame, duplicates], ignore_index=True)
        frame = frame.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    return frame


def profile_frame(frame: pd.DataFrame, target: str) -> dict[str, Any]:
    features = frame.drop(columns=[target])
    numeric = features.select_dtypes(include="number").columns
    return {
        "n_rows": len(frame),
        "n_features": int(features.shape[1]),
        "positive_rate": float(frame[target].mean()),
        "class_counts": {str(k): int(v) for k, v in frame[target].value_counts().items()},
        "missing_fraction": float(features.isna().to_numpy().mean()),
        "feature_types": {
            "numeric": len(numeric),
            "categorical": int(features.shape[1] - len(numeric)),
        },
        "columns": list(features.columns),
    }


def _store(
    session: Session,
    frame: pd.DataFrame,
    *,
    name: str,
    kind: DatasetKind,
    target: str,
    generator: dict[str, Any],
) -> m.Dataset:
    payload = frame.to_csv(index=False).encode()
    checksum = hashlib.sha256(payload).hexdigest()
    existing = session.scalar(select(m.Dataset).where(m.Dataset.checksum == checksum))
    if existing is not None:
        return existing
    path = get_settings().datasets_dir / f"{checksum[:16]}.csv"
    path.write_bytes(payload)
    path.chmod(0o444)
    profile = profile_frame(frame, target)
    dataset = m.Dataset(
        name=name,
        kind=kind,
        path=str(path),
        checksum=checksum,
        target=target,
        n_rows=profile["n_rows"],
        n_features=profile["n_features"],
        profile=profile,
        generator=generator,
    )
    session.add(dataset)
    session.flush()
    return dataset


def create_synthetic(
    session: Session, preset: str = "synthetic_imbalanced", seed: int = 7, n_rows: int | None = None
) -> m.Dataset:
    if preset not in PRESETS:
        raise ValueError(f"unknown dataset preset: {preset}")
    frame = generate_frame(preset, seed, n_rows)
    return _store(
        session,
        frame,
        name=f"{preset} (seed {seed})",
        kind=DatasetKind.SYNTHETIC,
        target="target",
        generator={"preset": preset, "seed": seed, "n_rows": n_rows or PRESETS[preset]["n_rows"]},
    )


def ingest_csv(session: Session, content: bytes, *, name: str, target: str) -> m.Dataset:
    """Validate and store a user CSV. Cell contents are data and are never interpreted."""
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError(f"file exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    try:
        frame = pd.read_csv(io.BytesIO(content))
    except (pd.errors.ParserError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"not a readable CSV file: {exc}") from exc
    if frame.shape[1] > MAX_UPLOAD_COLUMNS:
        raise ValueError(f"more than {MAX_UPLOAD_COLUMNS} columns")
    bad = [str(col) for col in frame.columns if not safe_identifier(str(col))]
    if bad:
        raise ValueError(f"unsupported column names: {bad[:5]}")
    if target not in frame.columns:
        raise ValueError(f"target column '{target}' not found")
    values = set(frame[target].dropna().unique().tolist())
    if not values <= {0, 1} or len(values) != 2:
        raise ValueError("target must be binary with values 0 and 1, both present")
    if frame[target].isna().any():
        raise ValueError("target contains missing values")
    if len(frame) < 200 or frame[target].sum() < 20:
        raise ValueError("need at least 200 rows and 20 positive examples")
    return _store(session, frame, name=name, kind=DatasetKind.UPLOADED, target=target, generator={})


def load_frame(dataset: m.Dataset) -> pd.DataFrame:
    path = Path(dataset.path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != dataset.checksum:
        raise RuntimeError(f"dataset {dataset.id} failed its checksum; file was modified")
    return pd.read_csv(path)
