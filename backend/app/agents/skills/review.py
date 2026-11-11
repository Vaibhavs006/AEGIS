"""Adversarial review. The reviewer recomputes evidence itself rather than reading the
evaluator's conclusions, and reports findings whether or not they are convenient."""

from __future__ import annotations

from typing import Any

from app.agents.runtime import SkillContext, skill
from app.agents.skills import common
from app.agents.skills.evaluation import BASE_ALPHA, repeated_split_delta, single_split_delta
from app.evaluation.verification import DISCREPANCY_TOLERANCE, VERIFIED_KEYS
from app.experiments.tracker import BudgetExceeded
from app.schemas.contracts import (
    Critique,
    EvaluationReport,
    LeakageReport,
    ReviewFinding,
    ReviewReport,
)
from app.schemas.enums import ReviewVerdict, Severity
from app.schemas.enums import TaskCategory as C

SUSPICIOUS_ROC_AUC = 0.995
OVERFIT_GAP = 0.35
REPRODUCTION_TOLERANCE = 1e-9
ARITHMETIC_TOLERANCE = 1e-9
CHECKS = [
    "metric_verification",
    "shared_test_rows",
    "leakage_independent_audit",
    "suspicious_performance",
    "selection_basis",
    "claim_recomputation",
    "evidence_design",
    "multiple_comparisons",
    "completeness",
    "generalisation_gap",
    "disclosure",
    "reproduction",
]


@skill(C.ADVERSARIAL_REVIEW)
def adversarial_review(ctx: SkillContext) -> ReviewReport:
    report = ctx.require(C.EVALUATION, EvaluationReport)
    generation = int(ctx.task.input.get("generation", 0))
    primary = report.primary_metric
    found, failed = common.entries(ctx, generation, primary)
    by_key = {e.key: e for e in found}
    reps = common.replications(ctx, generation)
    dataset = common.dataset(ctx)
    findings: list[ReviewFinding] = []

    def add(check: str, severity: Severity, detail: str, **kw: Any) -> None:
        findings.append(ReviewFinding(check=check, severity=severity, detail=detail, **kw))

    baseline = by_key.get(report.baseline_key)
    selected = by_key.get(report.selected_key)
    if baseline is None or selected is None:
        add("completeness", Severity.CRITICAL, "report refers to experiments that have no successful run")
        return ReviewReport(
            verdict=ReviewVerdict.REJECT, findings=findings, required_actions=[], checks_run=["completeness"]
        )

    # 1. Reported metrics must be reproducible from stored predictions.
    for entry in found:
        _, discrepancy = ctx.tool("verify_metrics", run_id=entry.run.id)
        if discrepancy > DISCREPANCY_TOLERANCE:
            add(
                "metric_verification",
                Severity.CRITICAL,
                f"reported metrics of '{entry.key}' differ from predictions by {discrepancy:.3g}",
                evidence={"experiment": entry.key, "discrepancy": discrepancy},
            )

    # 2. Compared models must have been scored on identical test rows.
    digests = {e.key: e.run.metrics.get("test_index_sha256") for e in found}
    if len(set(digests.values())) > 1:
        add(
            "shared_test_rows",
            Severity.CRITICAL,
            "compared experiments were evaluated on different test rows",
            evidence=digests,
        )

    # 3. Independent deep leakage audit, regardless of what the first audit concluded.
    audit = LeakageReport.model_validate(ctx.tool("leakage_audit", depth="deep"))
    used_excluded = set(selected.run.config.get("excluded_features", []))
    missed = sorted(set(audit.excluded_features) - used_excluded)
    if missed:
        add(
            "leakage_independent_audit",
            Severity.CRITICAL,
            f"features {missed} leak the target but were used by the experiments",
            evidence={"features": missed},
            required_action="exclude_features:" + ",".join(missed),
        )
    for finding in audit.findings:
        if finding.check == "duplicate_rows":
            add("leakage_independent_audit", Severity.MINOR, finding.detail, evidence={"check": finding.check})

    # 4. Implausibly good scores usually mean leakage.
    roc = selected.metric("test", "roc_auc")
    if roc >= SUSPICIOUS_ROC_AUC:
        add(
            "suspicious_performance",
            Severity.MAJOR,
            f"selected model has test ROC-AUC {roc:.4f}; investigate leakage before trusting it",
            evidence={"roc_auc": roc},
        )

    # 5. Selection must use validation data and match the stated rule.
    best_val = max(found, key=lambda e: (e.metric("val", primary), e is baseline, e.key))
    if best_val.key != report.selected_key:
        add(
            "selection_basis",
            Severity.MAJOR,
            f"report selects '{report.selected_key}' but '{best_val.key}' has the highest validation {primary}",
        )
    if "validation" not in report.selection_basis:
        add("selection_basis", Severity.MAJOR, "selection rule does not use validation data")

    # 6. Recompute every claim independently.
    n_boot = int(ctx.param("bootstrap_samples", 1000))
    seed = int(ctx.param("bootstrap_seed", 1729))
    comparisons = max(1, len(found) - 1)
    alpha = BASE_ALPHA / comparisons if report.multiple_comparison_correction == "bonferroni" else BASE_ALPHA
    for claim in report.claims:
        entry = by_key.get(claim.experiment_key)
        if entry is None:
            add("claim_recomputation", Severity.MAJOR, "claim refers to a missing experiment", claim=claim.text)
            continue
        if claim.basis == "repeated_splits":
            interval = (
                repeated_split_delta(
                    reps[claim.experiment_key], reps[report.baseline_key], metric=claim.metric, alpha=alpha
                )
                if claim.experiment_key in reps and report.baseline_key in reps
                else None
            )
            if interval is None or abs(interval.estimate - claim.delta) > ARITHMETIC_TOLERANCE:
                add(
                    "claim_recomputation",
                    Severity.MAJOR,
                    "replication statistics could not be reproduced from stored runs",
                    claim=claim.text,
                )
                continue
        else:
            interval = single_split_delta(
                entry.run, baseline.run, metric=claim.metric, n_boot=n_boot, alpha=alpha, seed=seed
            )
            if interval is None:
                add("claim_recomputation", Severity.CRITICAL, "claim compares different test rows", claim=claim.text)
                continue
        if claim.supported and interval.low <= 0:
            add(
                "claim_recomputation",
                Severity.MAJOR,
                "improvement claim is not supported when the interval is recomputed "
                f"independently ({interval.low:+.4f} to {interval.high:+.4f})",
                claim=claim.text,
                evidence={"low": interval.low, "high": interval.high, "seed": seed},
                required_action="replicate",
            )

    # 7. Positive claims resting on one partition need replication.
    supported = [c for c in report.claims if c.supported]
    if report.design == "single_split" and supported:
        add(
            "evidence_design",
            Severity.MAJOR,
            f"{len(supported)} improvement claim(s) rest on a single train/test partition; "
            "variation across partitions is unmeasured",
            evidence={"claims": [c.experiment_key for c in supported]},
            required_action="replicate",
        )
    elif report.design == "single_split":
        add("evidence_design", Severity.MINOR, "all comparisons use a single partition")

    # 8. Multiple comparisons.
    if comparisons >= 3 and report.multiple_comparison_correction is None and supported:
        add(
            "multiple_comparisons",
            Severity.MINOR,
            f"{comparisons} comparisons were made without correction; some supported claims may be chance findings",
        )

    # 9. Nothing may be silently dropped.
    reported = {c.experiment_key for c in report.comparisons}
    dropped = sorted(set(by_key) - reported)
    if dropped:
        add("completeness", Severity.MAJOR, f"experiments missing from the comparison: {dropped}")
    undisclosed = sorted(set(failed) - set(report.failed_runs))
    if undisclosed:
        add("completeness", Severity.MAJOR, f"failed experiments not disclosed: {undisclosed}")

    # 10. Generalisation gap of the selected model.
    gap = selected.metric("train", primary) - selected.metric("test", primary)
    if gap > OVERFIT_GAP:
        add(
            "generalisation_gap",
            Severity.MINOR,
            f"selected model's train {primary} exceeds test by {gap:.3f}; it overfits the training partition",
            evidence={"gap": gap},
        )

    # 11. Required disclosures.
    text = " ".join(report.limitations).lower()
    if dataset.kind == "synthetic" and "synthetic" not in text:
        add("disclosure", Severity.MAJOR, "limitations do not state that the data is synthetic")
    if any(e.run.simulated for e in found) and "simulated" not in text:
        add("disclosure", Severity.MAJOR, "limitations do not state that runs were simulated")

    # 12. Reproduce the selected run from its recorded configuration.
    reproduction: dict[str, Any] = {"attempted": False}
    try:
        rerun = ctx.tool(
            "sandbox_run", spec=selected.spec(), experiment_key=selected.key, generation=generation, force=True
        )
        diffs = (
            [
                abs(float(rerun.metrics[s][k]) - float(selected.run.metrics[s][k]))
                for s in ("val", "test")
                for k in VERIFIED_KEYS
            ]
            if rerun.metrics
            else [float("inf")]
        )
        reproduction = {
            "attempted": True,
            "run_id": str(rerun.id),
            "original_run_id": str(selected.run.id),
            "max_abs_difference": max(diffs),
            "reproduced": max(diffs) <= REPRODUCTION_TOLERANCE,
            "simulated": rerun.simulated,
        }
        if not reproduction["reproduced"]:
            add(
                "reproduction",
                Severity.MAJOR,
                f"re-running the selected configuration changed metrics by {max(diffs):.3g}",
                evidence=reproduction,
            )
    except BudgetExceeded as exc:
        reproduction = {"attempted": False, "reason": str(exc)}
        add("reproduction", Severity.MINOR, "reproduction skipped: sandbox budget exhausted")

    blocking = [f for f in findings if f.severity in (Severity.CRITICAL, Severity.MAJOR)]
    actions = sorted({f.required_action for f in findings if f.required_action})
    verdict = ReviewVerdict.REVISE if blocking else ReviewVerdict.ACCEPT
    critique = ctx.llm(
        Critique,
        purpose="review_narrative",
        prompt="State plainly what is wrong with the conclusions, if anything.",
        context={
            "facts": [f"[{f.severity}] {f.check}: {f.detail}" for f in findings],
            "concerns": actions,
            "summary": (
                f"{len(blocking)} blocking and {len(findings) - len(blocking)} minor finding(s) "
                f"from {len(CHECKS)} independent checks." + (f" Required: {', '.join(actions)}." if actions else "")
                if findings
                else f"No problems were found by {len(CHECKS)} independent checks."
            ),
        },
    )
    return ReviewReport(
        verdict=verdict,
        findings=findings,
        required_actions=actions,
        checks_run=CHECKS,
        reproduction=reproduction,
        narrative=critique.narrative,
    )
