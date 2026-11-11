"""Unit tests: bandit routing, reward, resource allocation, metrics, leakage audit, memory."""

from __future__ import annotations

import numpy as np
import pytest
from sklearn.metrics import average_precision_score

from app.coordination.resources import Demand, allocate, uniform_allocate
from app.evaluation import leakage
from app.evaluation.metrics import (
    brier_score,
    calibration_summary,
    compute_metrics,
    corrected_resampled_ttest,
    expected_calibration_error,
    mean_ci,
    paired_bootstrap_delta,
)
from app.experiments.datasets import generate_frame
from app.memory import store
from app.memory.embeddings import HashingEmbedder
from app.routing.linucb import LinUCB
from app.routing.reward import Outcome, compute_reward
from app.schemas.enums import MemoryKind, MemoryStatus


def test_linucb_update_matches_closed_form() -> None:
    bandit = LinUCB(dim=2, alpha=0.5, ridge=1.0)
    x = np.array([1.0, 0.0])
    bandit.update("a", x, 1.0)
    # A = I + xx^T = diag(2, 1); b = (1, 0); theta = (0.5, 0); bonus = 0.5 * sqrt(1/2)
    scores = bandit.scores(["a"], x)["a"]
    assert scores["mean"] == pytest.approx(0.5)
    assert scores["bonus"] == pytest.approx(0.5 * np.sqrt(0.5))
    assert bandit.pulls["a"] == 1


def test_linucb_learns_context_dependent_best_arm() -> None:
    rng = np.random.default_rng(0)
    bandit = LinUCB(dim=3, alpha=0.4)
    contexts = [np.array([1.0, 0.0, 1.0]), np.array([0.0, 1.0, 1.0])]
    true = {"cheap": [0.8, 0.2], "strong": [0.3, 0.9]}  # expected reward per context
    for step in range(400):
        i = step % 2
        arm, _ = bandit.select(["cheap", "strong"], contexts[i])
        bandit.update(arm, contexts[i], float(rng.random() < true[arm][i]))
    assert bandit.select(["cheap", "strong"], contexts[0])[0] == "cheap"
    assert bandit.select(["cheap", "strong"], contexts[1])[0] == "strong"
    restored = LinUCB.from_state(bandit.to_state())
    assert restored.select(["cheap", "strong"], contexts[1])[0] == "strong"
    assert restored.pulls == bandit.pulls


def test_linucb_ties_break_by_name_for_reproducibility() -> None:
    bandit = LinUCB(dim=2)
    assert bandit.select(["zeta", "alpha"], np.array([1.0, 1.0]))[0] == "alpha"


def test_reward_uses_verified_outcome_and_is_bounded() -> None:
    good, parts = compute_reward(Outcome(True, 1.0, latency_s=0, sandbox_seconds=0, cost_usd=0))
    assert good == pytest.approx(0.8)
    failed, _ = compute_reward(Outcome(False, 1.0, 0, 0, 0))
    assert failed == 0.0  # quality is ignored when the task failed
    slow, _ = compute_reward(Outcome(True, 1.0, latency_s=1e6, sandbox_seconds=1e6, cost_usd=0))
    assert slow == pytest.approx(0.6)
    assert 0.0 <= compute_reward(Outcome(True, 5.0, 0, 0, 0))[0] <= 1.0
    assert parts["quality_used"] == 1.0


def test_allocation_respects_budget_minimums_and_value() -> None:
    demands = [
        Demand("reproductions", 1, 3, 1.0, 5.0, decay=0.5),
        Demand("replication_splits", 3, 5, 3.0, 3.0, decay=0.7),
        Demand("optimization_trials", 2, 10, 2.0, 2.0, decay=0.9),
    ]
    plan = allocate(30, demands)
    cost = sum(plan[d.name] * d.unit_cost for d in demands)
    assert cost <= 30
    assert all(d.min_units <= plan[d.name] <= d.max_units for d in demands)
    tight = allocate(4, demands)  # cannot afford every minimum
    assert tight["reproductions"] == 1 and tight["replication_splits"] == 1 and tight["optimization_trials"] == 0
    greedy = uniform_allocate(12, [demands[2], demands[1], demands[0]])
    assert greedy == {"optimization_trials": 6, "replication_splits": 0, "reproductions": 0}
    assert allocate(12, demands)["replication_splits"] >= 3  # the optimiser protects replication


def test_metrics_match_reference_implementations() -> None:
    rng = np.random.default_rng(1)
    y = (rng.random(500) < 0.1).astype(int)
    s = np.clip(rng.normal(0.2 + 0.4 * y, 0.2), 0, 1)
    assert compute_metrics(y, s, 0.5)["pr_auc"] == pytest.approx(average_precision_score(y, s))


def test_paired_bootstrap_detects_a_real_difference_and_not_a_null_one() -> None:
    rng = np.random.default_rng(2)
    y = (rng.random(1500) < 0.1).astype(int)
    weak = rng.normal(0.5 * y, 1.0)
    strong = rng.normal(2.5 * y, 1.0)
    real = paired_bootstrap_delta(y, strong, weak, metric="pr_auc", n_boot=300, seed=0)
    assert real.low > 0 and real.p_positive == 1.0
    null = paired_bootstrap_delta(y, weak, weak.copy(), metric="pr_auc", n_boot=300, seed=0)
    assert null.estimate == 0.0 and null.low <= 0 <= null.high


def test_corrected_resampled_ttest_is_wider_than_the_naive_interval() -> None:
    diffs = np.array([0.05, 0.07, 0.04, 0.06, 0.08])
    corrected = corrected_resampled_ttest(diffs, n_train=600, n_test=200)
    naive = mean_ci(diffs.tolist())
    assert corrected.estimate == pytest.approx(0.06)
    assert (corrected.high - corrected.low) > (naive["high"] - naive["low"])
    # variance factor is (1/k + n_test/n_train) = 0.2 + 1/3
    expected_se = np.sqrt((0.2 + 1 / 3) * np.var(diffs, ddof=1))
    assert (corrected.high - corrected.estimate) == pytest.approx(2.7764451 * expected_se, rel=1e-5)
    with pytest.raises(ValueError):
        corrected_resampled_ttest(np.array([0.1]), n_train=10, n_test=5)


def test_calibration_metrics_and_sample_size_guard() -> None:
    conf = np.array([0.9] * 10 + [0.1] * 10)
    correct = np.array([1] * 9 + [0] + [0] * 9 + [1], dtype=float)
    assert expected_calibration_error(conf, correct) == pytest.approx(0.0)
    assert brier_score(conf, correct) == pytest.approx(np.mean((conf - correct) ** 2))
    assert expected_calibration_error(np.full(20, 0.9), np.zeros(20)) == pytest.approx(0.9)
    few = calibration_summary([0.9] * 5, [True] * 5)
    assert few["available"] is False and "brier" not in few
    assert calibration_summary([0.9] * 40, [True] * 36 + [False] * 4)["available"] is True


def test_leakage_audit_depths() -> None:
    linear = generate_frame("synthetic_imbalanced_leaky", seed=3, n_rows=1500)
    quick = leakage.audit(linear, "target", "quick")
    assert quick.excluded_features == ["post_outcome_flag"]
    assert "duplicate_rows" not in {f.check for f in quick.findings}
    assert "duplicate_rows" in {f.check for f in leakage.audit(linear, "target", "deep").findings}
    hidden = generate_frame("synthetic_imbalanced_nonlinear_leak", seed=3, n_rows=1500)
    assert leakage.audit(hidden, "target", "quick").excluded_features == []
    assert leakage.audit(hidden, "target", "deep").excluded_features == ["audit_score"]
    clean = generate_frame("synthetic_imbalanced", seed=3, n_rows=1500)
    assert leakage.audit(clean, "target", "deep").excluded_features == []


def test_synthetic_data_is_reproducible() -> None:
    a = generate_frame("synthetic_imbalanced", seed=5, n_rows=500)
    b = generate_frame("synthetic_imbalanced", seed=5, n_rows=500)
    assert a.equals(b)
    assert not a.equals(generate_frame("synthetic_imbalanced", seed=6, n_rows=500))


def test_hashing_embedder_is_deterministic_and_lexical() -> None:
    embedder = HashingEmbedder(384)
    a, b, c = embedder.embed(["class imbalance oversampling", "oversampling for class imbalance", "tax law"])
    assert np.linalg.norm(a) == pytest.approx(1.0)
    assert a @ b > a @ c
    assert np.array_equal(a, embedder.embed(["class imbalance oversampling"])[0])


def test_memory_deduplicates_versions_filters_and_ranks(clean_db) -> None:
    db = clean_db
    first = store.write(db, kind=MemoryKind.PROCEDURAL, title="Best params", content="C=1 works", key="k1")
    again = store.write(db, kind=MemoryKind.PROCEDURAL, title="Best params", content="C=1 works", key="k1")
    assert first.action == "created" and again.action == "deduplicated" and again.item.id == first.item.id
    newer = store.write(db, kind=MemoryKind.PROCEDURAL, title="Best params", content="C=10 works better", key="k1")
    assert newer.action == "superseded" and newer.item.version == 2
    assert newer.item.supersedes_id == first.item.id and first.item.status == MemoryStatus.ARCHIVED
    store.write(
        db,
        kind=MemoryKind.SEMANTIC,
        title="Leak",
        content="feature post_outcome_flag leaks the target",
        meta={"type": "leakage", "dataset_checksum": "abc"},
        source_quality=0.9,
    )
    store.write(
        db,
        kind=MemoryKind.SEMANTIC,
        title="Leak rumour",
        content="feature post_outcome_flag leaks the target maybe",
        meta={"type": "leakage", "dataset_checksum": "zzz"},
        source_quality=0.1,
    )
    hits = store.search(db, "which feature leaks the target", kinds=[MemoryKind.SEMANTIC], k=5)
    assert [h.item.title for h in hits] == ["Leak", "Leak rumour"]  # higher source quality ranks first
    filtered = store.search(db, "leak", meta_filter={"dataset_checksum": "abc"})
    assert [h.item.title for h in filtered] == ["Leak"]
    assert store.search(db, "leak", min_quality=0.5, kinds=[MemoryKind.SEMANTIC])[0].item.title == "Leak"
    assert all(h.item.status == MemoryStatus.ACTIVE for h in store.search(db, "params works", k=10))


def test_memory_expiry_archives_items(clean_db) -> None:
    from datetime import timedelta

    from app.database.base import utcnow

    item = store.write(clean_db, kind=MemoryKind.EPISODIC, title="Old run", content="something happened").item
    assert item.expires_at is not None
    item.expires_at = utcnow() - timedelta(days=1)
    clean_db.flush()
    assert store.archive_expired(clean_db) == 1
    assert store.search(clean_db, "something happened") == []
