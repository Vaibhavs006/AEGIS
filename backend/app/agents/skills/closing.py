from __future__ import annotations

import json
from typing import Any

from app.agents.runtime import SkillContext, skill
from app.agents.skills import common
from app.schemas.contracts import (
    EvaluationReport,
    HypothesisSet,
    LeakageReport,
    MemoryCurationReport,
    ReportOutput,
    ReviewReport,
)
from app.schemas.enums import MemoryKind
from app.schemas.enums import TaskCategory as C
from app.services import reports


@skill(C.MEMORY_CURATION)
def memory_curation(ctx: SkillContext) -> MemoryCurationReport:
    if not ctx.feature("memory"):
        return MemoryCurationReport(stored=[], deduplicated=0, superseded=0, lessons=["memory disabled"])
    evaluation = ctx.result(C.EVALUATION, EvaluationReport)
    review = ctx.result(C.ADVERSARIAL_REVIEW, ReviewReport)
    leakage = ctx.result(C.DATA_QUALITY, LeakageReport)
    hypothesis_set = ctx.result(C.HYPOTHESIS, HypothesisSet)
    dataset = common.dataset(ctx)
    evaluation_tasks = ctx.tasks(C.EVALUATION)
    generation = int(evaluation_tasks[-1].input.get("generation", 0)) if evaluation_tasks else 0
    tag = dataset.checksum[:12]
    accepted = review is None or review.verdict == "accept"
    # Knowledge from an unaccepted workflow is kept, at lower source quality.
    quality = 0.8 if accepted else 0.4
    written: list[dict[str, Any]] = []
    lessons: list[str] = []

    def store(**kwargs: Any) -> None:
        written.append(ctx.tool("memory_write", source_quality=quality, **kwargs))

    if evaluation is not None:
        selected = next(c for c in evaluation.comparisons if c.experiment_key == evaluation.selected_key)
        lessons.append(
            f"Selected {selected.name} with test {evaluation.primary_metric} "
            f"{selected.test_metrics.get(evaluation.primary_metric):.4f}."
        )
        store(
            kind=MemoryKind.EPISODIC,
            title=f"Workflow outcome: {ctx.project.name}",
            content=f"Objective: {ctx.project.objective}\n{lessons[-1]}\n"
            f"Design: {evaluation.design}. Review: {review.verdict if review else 'none'}.",
            key=f"workflow:{ctx.workflow.id}",
            meta={"type": "workflow_outcome", "dataset_checksum": dataset.checksum, "accepted": accepted},
            tags=["outcome", tag],
        )
        entry = next(
            (
                e
                for e in common.entries(ctx, generation, evaluation.primary_metric)[0]
                if e.key == evaluation.selected_key
            ),
            None,
        )
        if entry is not None:
            config = entry.run.config
            store(
                kind=MemoryKind.PROCEDURAL,
                title=f"Best hyperparameters for {config['model']}",
                content=f"On dataset {dataset.name} ({tag}) the best validated configuration of "
                f"{config['model']} was {json.dumps(config['params'], sort_keys=True)} with validation "
                f"{evaluation.primary_metric} {selected.val_metric:.4f}.",
                key=f"best_params:{config['model']}:{tag}",
                meta={
                    "type": "best_params",
                    "model": config["model"],
                    "params": config["params"],
                    "dataset_checksum": dataset.checksum,
                    "val_metric": selected.val_metric,
                },
                tags=["hyperparameters", config["model"], tag],
            )
        techniques = {h.key: h.technique for h in hypothesis_set.hypotheses} if hypothesis_set else {}
        hypothesis_of = {e.key: e.spec.get("hypothesis_key") for e in common.experiments(ctx, generation)}
        deltas = {hypothesis_of.get(c.experiment_key): c.delta for c in evaluation.claims}
        for verdict in evaluation.hypothesis_verdicts:
            technique = techniques.get(verdict.hypothesis_key)
            if technique is None:
                continue
            store(
                kind=MemoryKind.PROCEDURAL,
                title=f"Technique outcome: {technique} ({verdict.status})",
                content=f"{technique} on dataset {dataset.name} ({tag}): {verdict.status}. {verdict.rationale}",
                key=f"technique:{technique}:{tag}",
                meta={
                    "type": "technique_outcome",
                    "technique": technique,
                    "status": verdict.status,
                    "delta": deltas.get(verdict.hypothesis_key),
                    "dataset_checksum": dataset.checksum,
                    "design": evaluation.design,
                },
                tags=["technique", technique, verdict.status, tag],
            )
            if verdict.status != "supported":
                lessons.append(f"{technique}: {verdict.status}.")
    leaked = set(leakage.excluded_features if leakage else [])
    # Leaks found by any review round count, including rounds whose findings were fixed.
    for review_task in ctx.tasks(C.ADVERSARIAL_REVIEW):
        for finding in ReviewReport.model_validate(review_task.result).findings:
            if finding.check == "leakage_independent_audit" and finding.evidence.get("features"):
                leaked |= set(finding.evidence["features"])
    if review is not None:
        for finding in review.findings:
            if finding.severity in ("major", "critical"):
                lessons.append(f"Review: {finding.detail}")
    for feature in sorted(leaked):
        store(
            kind=MemoryKind.SEMANTIC,
            title=f"Leaking feature: {feature}",
            content=f"Feature '{feature}' of dataset {dataset.name} ({tag}) leaks the target and "
            "must be excluded from modelling.",
            key=f"leak:{tag}:{feature}",
            meta={"type": "leakage", "feature": feature, "dataset_checksum": dataset.checksum},
            tags=["leakage", tag],
        )
    return MemoryCurationReport(
        stored=written,
        deduplicated=sum(1 for w in written if w["action"] == "deduplicated"),
        superseded=sum(1 for w in written if w["action"] == "superseded"),
        lessons=lessons,
    )


@skill(C.REPORTING)
def reporting(ctx: SkillContext) -> ReportOutput:
    bundle = reports.build(ctx.session, ctx.workflow, list(ctx.param("charts", ["model_comparison"])))
    artifacts = [
        ctx.tool(
            "artifact_write",
            name="research_report.md",
            kind="report",
            media_type="text/markdown",
            content=bundle.markdown,
            meta={"headline": bundle.headline, "sections": bundle.sections},
        )
    ]
    for name, figure in bundle.charts.items():
        artifacts.append(
            ctx.tool(
                "artifact_write",
                name=f"chart_{name}.json",
                kind="chart",
                media_type="application/vnd.plotly.v1+json",
                content=json.dumps(figure),
                meta={"chart": name},
            )
        )
    evaluation = ctx.result(C.EVALUATION, EvaluationReport)
    if evaluation is not None:
        artifacts.append(
            ctx.tool(
                "artifact_write",
                name="evaluation_summary.json",
                kind="evaluation",
                media_type="application/json",
                content=evaluation.model_dump_json(indent=1),
            )
        )
    artifacts.append(
        ctx.tool(
            "artifact_write",
            name="reproducibility_package.zip",
            kind="package",
            media_type="application/zip",
            bundle=bundle.package,
            meta={"files": len(bundle.package)},
        )
    )
    return ReportOutput(
        artifact_ids=[str(a.id) for a in artifacts],
        report_path=artifacts[0].path,
        sections=bundle.sections,
        headline=bundle.headline,
    )
