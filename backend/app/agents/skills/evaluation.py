from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sqlalchemy import select

from app.agents.runtime import SkillContext, skill
from app.agents.skills import common
from app.agents.skills.common import Entry
from app.database import models as m
from app.evaluation.metrics import Interval, corrected_resampled_ttest, paired_bootstrap_delta
from app.evaluation.verification import DISCREPANCY_TOLERANCE, load_predictions
from app.schemas.contracts import (
    Claim,
    Critique,
    EvaluationReport,
    HypothesisSet,
    HypothesisVerdict,
    ModelComparison,
)
from app.schemas.enums import HypothesisStatus, RunStatus
from app.schemas.enums import TaskCategory as C

BASE_ALPHA = 0.05
_COMPARATORS = {
    ">=": lambda a, b: a >= b,
    ">": lambda a, b: a > b,
    "<=": lambda a, b: a <= b,
    "<": lambda a, b: a < b,
}


@dataclass(frozen=True)
class Comparison:
    interval: Interval
    design: str
    n_units: int


def test_arrays(run: m.ExperimentRun) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    frame = load_predictions(run)
    part = frame[frame["split"] == "test"].sort_values("row")
    return part["row"].to_numpy(), part["y_true"].to_numpy(), part["y_score"].to_numpy()


def single_split_delta(
    candidate: m.ExperimentRun, baseline: m.ExperimentRun, *, metric: str, n_boot: int, alpha: float, seed: int
) -> Interval | None:
    """Paired bootstrap on the shared test rows. None when the rows differ."""
    rows_a, y_a, s_a = test_arrays(candidate)
    rows_b, y_b, s_b = test_arrays(baseline)
    if not (np.array_equal(rows_a, rows_b) and np.array_equal(y_a, y_b)):
        return None
    return paired_bootstrap_delta(
        y_a,
        s_a,
        s_b,
        metric=metric,
        threshold_a=float(candidate.metrics.get("threshold", 0.5)),
        threshold_b=float(baseline.metrics.get("threshold", 0.5)),
        n_boot=n_boot,
        alpha=alpha,
        seed=seed,
    )


def repeated_split_delta(
    candidate: m.Experiment, baseline: m.Experiment, *, metric: str, alpha: float
) -> Interval | None:
    """Corrected resampled t-test over replication splits shared by both experiments."""

    def by_split(experiment: m.Experiment) -> dict[int, m.ExperimentRun]:
        return {int(r.config["split_seed"]): r for r in experiment.runs if r.status == RunStatus.SUCCEEDED}

    a, b = by_split(candidate), by_split(baseline)
    shared = sorted(set(a) & set(b))
    if len(shared) < 2:
        return None
    diffs = np.asarray([a[s].metrics["test"][metric] - b[s].metrics["test"][metric] for s in shared])
    reference = a[shared[0]].metrics
    return corrected_resampled_ttest(
        diffs, n_train=int(reference["train"]["n"]), n_test=int(reference["test"]["n"]), alpha=alpha
    )


def compare(
    ctx: SkillContext,
    entry: Entry,
    baseline: Entry,
    reps: dict[str, m.Experiment],
    *,
    metric: str,
    n_boot: int,
    alpha: float,
    seed: int,
) -> Comparison | None:
    if entry.key in reps and baseline.key in reps:
        interval = repeated_split_delta(reps[entry.key], reps[baseline.key], metric=metric, alpha=alpha)
        if interval is not None:
            return Comparison(interval, "repeated_splits", interval.n)
    interval = single_split_delta(entry.run, baseline.run, metric=metric, n_boot=n_boot, alpha=alpha, seed=seed)
    return Comparison(interval, "single_split", 1) if interval else None


def claim_text(name: str, metric: str, interval: Interval, provisional: bool = False) -> tuple[str, bool]:
    span = (
        f"{interval.estimate:+.4f} ({interval.confidence:.1%} CI {interval.low:+.4f} to "
        f"{interval.high:+.4f}; {interval.method})"
    )
    if interval.low > 0 and provisional:
        return (
            f"{name} is ahead of the baseline on test {metric} by {span}, but on one "
            "partition only; it was not replicated, so this is not counted as supported.",
            False,
        )
    if interval.low > 0:
        return f"{name} improves test {metric} over the baseline by {span}.", True
    if interval.high < 0:
        return f"{name} is worse than the baseline on test {metric} by {span}.", False
    return f"No reliable difference in test {metric} between {name} and the baseline: {span}.", False


@skill(C.EVALUATION)
def evaluation(ctx: SkillContext) -> EvaluationReport:
    generation = int(ctx.task.input.get("generation", 0))
    charter = common.charter(ctx)
    primary = charter.primary_metric
    n_boot = int(ctx.param("bootstrap_samples", 500))
    correction = ctx.param("correction")
    seed = int(ctx.param("bootstrap_seed", 0))

    found, failed = common.entries(ctx, generation, primary)
    baseline = next((e for e in found if e.experiment.kind == "baseline"), None)
    if baseline is None:
        raise RuntimeError("no successful baseline run to compare against")
    others = [e for e in found if e is not baseline]
    reps = common.replications(ctx, generation)
    hypothesis_set = ctx.require(C.HYPOTHESIS, HypothesisSet)
    hypothesis_metric = {h.key: h.metric for h in hypothesis_set.hypotheses}

    discrepancies: dict[str, float] = {}
    for entry in found:
        _, discrepancy = ctx.tool("verify_metrics", run_id=entry.run.id)
        discrepancies[entry.key] = discrepancy

    alpha = BASE_ALPHA / len(others) if correction == "bonferroni" and others else BASE_ALPHA
    comparisons: list[ModelComparison] = []
    claims: list[Claim] = []
    verdicts: dict[str, HypothesisVerdict] = {}
    designs: set[str] = set()
    n_units = 1

    def row(entry: Entry, metric: str, result: Comparison | None) -> ModelComparison:
        interval = result.interval if result else None
        return ModelComparison(
            experiment_key=entry.key,
            name=entry.experiment.name,
            n_seeds=result.n_units if result else 1,
            val_metric=entry.metric("val", primary),
            test_metric=entry.metric("test", metric),
            test_metrics={k: float(v) for k, v in entry.run.metrics["test"].items() if isinstance(v, int | float)},
            delta_vs_baseline=interval.estimate if interval else None,
            ci_low=interval.low if interval else None,
            ci_high=interval.high if interval else None,
            ci_method=interval.method if interval else None,
            significant=(interval.low > 0 or interval.high < 0) if interval else None,
            metrics_verified=discrepancies[entry.key] <= DISCREPANCY_TOLERANCE,
            max_metric_discrepancy=discrepancies[entry.key],
        )

    comparisons.append(row(baseline, primary, None))
    for entry in others:
        hypothesis_key = entry.experiment.spec.get("hypothesis_key")
        metric = hypothesis_metric.get(hypothesis_key, primary)
        result = compare(ctx, entry, baseline, reps, metric=metric, n_boot=n_boot, alpha=alpha, seed=seed)
        comparisons.append(row(entry, metric, result))
        if result is None:
            continue
        designs.add(result.design)
        n_units = max(n_units, result.n_units)
        # Once replication exists, a claim resting on a single partition is provisional.
        provisional = bool(reps) and result.design == "single_split"
        text, supported = claim_text(entry.experiment.name, metric, result.interval, provisional)
        claims.append(
            Claim(
                text=text,
                experiment_key=entry.key,
                metric=metric,
                delta=result.interval.estimate,
                ci_low=result.interval.low,
                ci_high=result.interval.high,
                supported=supported,
                basis=result.design,
            )
        )
        if hypothesis_key:
            if supported:
                status = "supported"
            elif result.interval.high < 0:
                status = "refuted"
            else:
                status = "inconclusive"
            verdicts[hypothesis_key] = HypothesisVerdict(hypothesis_key=hypothesis_key, status=status, rationale=text)

    selected = max(found, key=lambda e: (e.metric("val", primary), e is baseline, e.key))
    selected_claim = next((c for c in claims if c.experiment_key == selected.key and c.metric == primary), None)
    if selected is not baseline and selected_claim is None:
        # The selected model was judged on another metric; compare it on the primary one too.
        extra = compare(ctx, selected, baseline, reps, metric=primary, n_boot=n_boot, alpha=alpha, seed=seed)
        if extra is not None:
            text, supported = claim_text(
                selected.experiment.name, primary, extra.interval, bool(reps) and extra.design == "single_split"
            )
            selected_claim = Claim(
                text=text,
                experiment_key=selected.key,
                metric=primary,
                delta=extra.interval.estimate,
                ci_low=extra.interval.low,
                ci_high=extra.interval.high,
                supported=supported,
                basis=extra.design,
            )
            claims.append(selected_claim)

    criteria: dict[str, bool] = {}
    for criterion in charter.success_criteria:
        check = _COMPARATORS[criterion.comparator]
        if criterion.metric.startswith("delta_"):
            criteria[criterion.metric] = bool(
                selected_claim and selected_claim.supported and check(selected_claim.delta, criterion.threshold)
            )
        elif criterion.metric == "metric_discrepancy":
            criteria[criterion.metric] = check(max(discrepancies.values()), criterion.threshold)

    for row_db in ctx.session.scalars(select(m.Hypothesis).where(m.Hypothesis.workflow_id == ctx.workflow.id)):
        verdict = verdicts.get(row_db.key)
        if verdict:
            row_db.status = HypothesisStatus(verdict.status)
            row_db.verdict = {**row_db.verdict, "rationale": verdict.rationale, "generation": generation}

    design = "repeated_splits" if "repeated_splits" in designs else "single_split"
    dataset = common.dataset(ctx)
    test_positives = int(baseline.run.metrics["test"]["positives"])
    limitations = [f"The test partition contains {test_positives} positive examples."]
    if dataset.kind == "synthetic":
        limitations.append(
            "Results come from a synthetic dataset and describe that generator only; they "
            "are not findings about any real population."
        )
    if design == "single_split":
        limitations.append(
            "All comparisons use one train/validation/test partition; intervals reflect "
            "test-set sampling only, not variation across partitions."
        )
    if any(e.run.simulated for e in found):
        limitations.append("Runs were produced by the mock executor and are simulated, not measured.")
    if any(e.experiment.kind == "optimization" for e in found):
        limitations.append(
            "Hyperparameters were selected on the validation partition, so validation "
            "scores of tuned models are optimistic; test scores are reported separately."
        )
    if correction is None and len(others) > 1:
        limitations.append(f"{len(others)} comparisons were made without multiple-comparison correction.")
    if failed:
        limitations.append(f"Experiments without a successful run: {', '.join(failed)}.")

    critique = ctx.llm(
        Critique,
        purpose="evaluation_narrative",
        prompt="Summarise what the measured comparisons do and do not show.",
        context={
            "facts": [c.text for c in claims],
            "concerns": limitations,
            "summary": f"{sum(c.supported for c in claims)} of {len(claims)} comparisons show an "
            f"improvement over the baseline whose interval excludes zero ({design.replace('_', ' ')}, "
            f"n={n_units}). The model with the highest validation {primary} is "
            f"{selected.experiment.name}.",
        },
    )
    return EvaluationReport(
        primary_metric=primary,
        baseline_key=baseline.key,
        selected_key=selected.key,
        selection_basis=f"highest validation {primary}",
        comparisons=comparisons,
        hypothesis_verdicts=list(verdicts.values()),
        claims=claims,
        design=design,
        n_splits=n_units,
        failed_runs=failed,
        narrative=critique.narrative,
        limitations=limitations,
        bootstrap_samples=n_boot,
        multiple_comparison_correction=correction,
        criteria_met=criteria,
    )
