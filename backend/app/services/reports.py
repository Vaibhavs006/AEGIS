"""Research report generation. Every number is read from stored results."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import REPO_ROOT
from app.database import models as m
from app.schemas.contracts import EvaluationReport, LeakageReport, ReviewReport
from app.schemas.enums import TaskCategory as C
from app.schemas.enums import TaskStatus


@dataclass
class ReportBundle:
    markdown: str
    headline: str
    sections: list[str]
    charts: dict[str, dict[str, Any]] = field(default_factory=dict)
    package: dict[str, str] = field(default_factory=dict)


def _tasks(session: Session, workflow_id: Any, category: str) -> list[m.Task]:
    return list(
        session.scalars(
            select(m.Task)
            .where(
                m.Task.workflow_id == workflow_id, m.Task.category == category, m.Task.status == TaskStatus.SUCCEEDED
            )
            .order_by(m.Task.finished_at)
        )
    )


def _fmt(value: float | None, digits: int = 4, signed: bool = False) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.{digits}f}" if signed else f"{value:.{digits}f}"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(out)


def build(session: Session, workflow: m.Workflow, chart_names: list[str]) -> ReportBundle:
    project = session.get_one(m.Project, workflow.project_id)
    dataset = session.get(m.Dataset, project.dataset_id) if project.dataset_id else None
    charter = workflow.charter
    evaluations = [EvaluationReport.model_validate(t.result) for t in _tasks(session, workflow.id, C.EVALUATION)]
    reviews = [ReviewReport.model_validate(t.result) for t in _tasks(session, workflow.id, C.ADVERSARIAL_REVIEW)]
    leakage = [LeakageReport.model_validate(t.result) for t in _tasks(session, workflow.id, C.DATA_QUALITY)]
    optimisations = [t.result for t in _tasks(session, workflow.id, C.OPTIMIZATION)]
    final = evaluations[-1] if evaluations else None
    experiments = list(
        session.scalars(
            select(m.Experiment).where(m.Experiment.workflow_id == workflow.id).order_by(m.Experiment.created_at)
        )
    )
    runs = [r for e in experiments for r in e.runs]
    simulated = any(r.simulated for r in runs)
    provider = workflow.config.get("provider", "mock")
    sections: list[str] = []
    parts: list[str] = []

    def section(title: str, body: str) -> None:
        sections.append(title)
        parts.append(f"## {title}\n\n{body.strip()}\n")

    notices = []
    if dataset is not None and dataset.kind == "synthetic":
        notices.append(
            "**Synthetic data.** All results below were measured on a generated dataset. "
            "They describe that generator and are not findings about any real population."
        )
    if simulated:
        notices.append(
            "**Simulated execution.** Runs used the mock executor; metrics are simulated "
            "test fixtures, not measurements."
        )
    if provider == "mock":
        notices.append(
            "**Rule-based reasoning.** Planning, synthesis and narrative steps used the "
            "deterministic mock provider, not a language model."
        )
    parts.append(f"# {charter.get('title', project.name)}\n\n" + "\n\n".join(f"> {n}" for n in notices) + "\n")

    criteria = "\n".join(
        f"- `{c['metric']} {c['comparator']} {c['threshold']}`: {c['description']}"
        for c in charter.get("success_criteria", [])
    )
    section(
        "Objective and charter",
        f"{charter.get('objective_summary', project.objective)}\n\n**Success criteria**\n\n{criteria}",
    )

    if final is not None:
        selected = next(c for c in final.comparisons if c.experiment_key == final.selected_key)
        baseline = next(c for c in final.comparisons if c.experiment_key == final.baseline_key)
        supported = [c for c in final.claims if c.supported]
        headline = (
            f"Selected model: {selected.name} (test {final.primary_metric} "
            f"{_fmt(selected.test_metrics.get(final.primary_metric))} vs baseline "
            f"{_fmt(baseline.test_metrics.get(final.primary_metric))}); "
            f"{len(supported)} of {len(final.claims)} improvement claims supported "
            f"({final.design.replace('_', ' ')}, n={final.n_splits})."
        )
        met = "\n".join(f"- `{k}`: {'met' if v else 'not met'}" for k, v in final.criteria_met.items())
        section("Summary", f"{headline}\n\n**Success criteria outcome**\n\n{met}\n\n{final.narrative}")
    else:
        headline = "The workflow finished without an evaluation; no results are reported."
        section("Summary", headline)

    sources = list(session.scalars(select(m.EvidenceSource).where(m.EvidenceSource.workflow_id == workflow.id)))
    if sources:
        rows = [
            [s.source_ref, s.citation or s.title, s.provider, _fmt(s.relevance, 2), _fmt(s.quality, 2)] for s in sources
        ]
        section(
            "Evidence",
            "Sources retrieved by the research provider. Summaries in the knowledge base are "
            "paraphrases and should be checked against the originals.\n\n"
            + _table(["Ref", "Citation", "Provider", "Relevance", "Quality"], rows),
        )

    hypotheses = list(
        session.scalars(select(m.Hypothesis).where(m.Hypothesis.workflow_id == workflow.id).order_by(m.Hypothesis.key))
    )
    if hypotheses:
        body = []
        for h in hypotheses:
            links = {"supports": [], "contradicts": []}
            for link in h.evidence_links:
                links.setdefault(link.stance, []).append(link.evidence.source_ref)
            body.append(
                f"**{h.key.upper()} — {h.status}.** {h.statement}\n\n"
                f"- Variable: {h.independent_variable}\n- Comparison: {h.comparison}\n"
                f"- Expected: {h.expected_outcome}\n- Confounders: {'; '.join(h.confounders)}\n"
                f"- Validation: {h.validation_strategy}\n"
                f"- Supporting sources: {', '.join(links['supports']) or 'none'}\n"
                f"- Cautionary sources: {', '.join(links['contradicts']) or 'none'}\n"
                f"- Outcome: {h.verdict.get('rationale', 'not evaluated')}"
            )
        section("Hypotheses", "\n\n".join(body))

    if dataset is not None:
        profile = dataset.profile
        body = (
            f"- Dataset: {dataset.name} ({dataset.kind})\n- SHA-256: `{dataset.checksum}`\n"
            f"- Rows: {dataset.n_rows}; features: {dataset.n_features}; positive rate: "
            f"{profile['positive_rate']:.4f}; missing cells: {profile['missing_fraction']:.4f}\n"
        )
        if dataset.generator:
            body += f"- Generator: `{json.dumps(dataset.generator, sort_keys=True)}`\n"
        if leakage:
            audit = leakage[-1]
            body += f"\n**Leakage audit ({audit.depth})**: checks run: {', '.join(audit.checks_run)}.\n\n"
            if audit.findings:
                body += _table(
                    ["Check", "Severity", "Feature", "Detail"],
                    [[f.check, f.severity, f.feature or "", f.detail] for f in audit.findings],
                )
                body += f"\n\nExcluded from all experiments: {', '.join(audit.excluded_features) or 'none'}."
            else:
                body += "No findings."
        section("Data and leakage audit", body)

    if final is not None:
        rows = [
            [
                c.name,
                c.experiment_key,
                _fmt(c.val_metric),
                _fmt(c.test_metric),
                _fmt(c.delta_vs_baseline, signed=True),
                f"{_fmt(c.ci_low, signed=True)} to {_fmt(c.ci_high, signed=True)}" if c.ci_low is not None else "n/a",
                c.ci_method or "",
                "yes" if c.metrics_verified else "NO",
            ]
            for c in final.comparisons
        ]
        body = (
            f"Primary metric: `{final.primary_metric}`. Selection rule: {final.selection_basis}. "
            f"Design: {final.design.replace('_', ' ')} (n={final.n_splits}). The `Test` column "
            "is the metric named in each hypothesis.\n\n"
            + _table(
                [
                    "Model",
                    "Key",
                    f"Val {final.primary_metric}",
                    "Test",
                    "Delta vs baseline",
                    "CI",
                    "Method",
                    "Verified",
                ],
                rows,
            )
            + "\n\n**Claims**\n\n"
            + "\n".join(f"- {'[supported]' if c.supported else '[not supported]'} {c.text}" for c in final.claims)
        )
        if len(evaluations) > 1:
            body += f"\n\nThis is evaluation round {len(evaluations)}; earlier rounds were revised after review."
        section("Results", body)

    for result in optimisations:
        search = result.get("search", {})
        if not search:
            continue
        body = (
            f"Model family: `{search.get('family')}`; {search.get('trials_per_sampler')} trials per sampler; "
            f"metric: validation {search.get('metric')}.\n\n"
            + _table(
                ["Strategy", "Best validation score"],
                [
                    ["Untuned", _fmt(search.get("untuned_val"))],
                    ["Random search", _fmt(search.get("random_best"))],
                    ["TPE (adaptive)", _fmt(search.get("tpe_best"))],
                ],
            )
            + "\n\nWith this few trials the difference between samplers is within noise unless "
            "stated otherwise in the benchmark report."
        )
        if search.get("warm_start_memory_id"):
            body += f"\n\nTPE was warm-started from organisational memory item `{search['warm_start_memory_id']}`."
        section("Hyperparameter optimisation", body)

    if reviews:
        body = []
        for index, review in enumerate(reviews, 1):
            body.append(f"**Round {index}: {review.verdict}.** {review.narrative}")
            if review.findings:
                body.append(
                    _table(
                        ["Check", "Severity", "Finding", "Required action"],
                        [[f.check, f.severity, f.detail, f.required_action or ""] for f in review.findings],
                    )
                )
            rep = review.reproduction
            if rep.get("attempted"):
                body.append(
                    f"Reproduction of the selected run: max absolute metric difference "
                    f"{rep['max_abs_difference']:.3g} ({'reproduced' if rep['reproduced'] else 'NOT reproduced'})."
                )
        if reviews[-1].verdict != "accept":
            body.append(
                "**Unresolved:** the final review did not accept the conclusions; treat the results accordingly."
            )
        section("Adversarial review", "\n\n".join(body))
    else:
        section("Adversarial review", "No adversarial review was run for this workflow.")

    if final is not None:
        section("Limitations", "\n".join(f"- {item}" for item in final.limitations))

    env = next((r.environment for r in runs if r.environment.get("runtime")), {})
    repro = [
        f"- Workflow ID: `{workflow.id}`",
        f"- Executor: `{workflow.config.get('executor')}`; sandbox image `{env.get('policy', {}).get('image', 'n/a')}`; network `{env.get('policy', {}).get('network', 'n/a')}`",
        f"- Runtime: `{json.dumps(env.get('runtime', {}), sort_keys=True)}`",
        f"- Declared dependencies: {', '.join(env.get('declared_dependencies', [])) or 'n/a'}",
        f"- Sandbox executions: {sum(1 for r in runs if r.reused_from_id is None)}; reused results: {sum(1 for r in runs if r.reused_from_id is not None)}",
        "- Each run stores its generated script, configuration, seeds, metrics, predictions and environment. "
        "The reproducibility package contains them; `README.md` inside it gives the command to re-run any experiment.",
    ]
    section("Reproducibility", "\n".join(repro))

    tasks = list(session.scalars(select(m.Task).where(m.Task.workflow_id == workflow.id).order_by(m.Task.created_at)))
    agents = {
        a.id: a.name for a in session.scalars(select(m.AgentInstance).where(m.AgentInstance.workflow_id == workflow.id))
    }
    rows = [
        [
            t.key,
            t.category,
            agents.get(t.assigned_agent_id, ""),
            "writing this report" if t.category == C.REPORTING and t.status == "running" else t.status,
            str(t.retry_count),
            f"{(t.finished_at - t.started_at).total_seconds():.1f}s" if t.started_at and t.finished_at else "",
        ]
        for t in tasks
    ]
    section("Appendix: task execution", _table(["Task", "Category", "Agent", "Status", "Retries", "Duration"], rows))

    bundle = ReportBundle(markdown="\n".join(parts), headline=headline, sections=sections)
    bundle.charts = _charts(final, optimisations, experiments, chart_names)
    bundle.package = _package(workflow, dataset, experiments, final, reviews, bundle.markdown)
    return bundle


def _charts(
    final: EvaluationReport | None,
    optimisations: list[dict[str, Any]],
    experiments: list[m.Experiment],
    names: list[str],
) -> dict[str, dict[str, Any]]:
    charts: dict[str, dict[str, Any]] = {}
    if final is not None and "model_comparison" in names:
        metric = final.primary_metric
        charts["model_comparison"] = {
            "data": [
                {
                    "type": "bar",
                    "name": f"validation {metric}",
                    "x": [c.name for c in final.comparisons],
                    "y": [c.val_metric for c in final.comparisons],
                },
                {
                    "type": "bar",
                    "name": f"test {metric}",
                    "x": [c.name for c in final.comparisons],
                    "y": [c.test_metrics.get(metric) for c in final.comparisons],
                },
            ],
            "layout": {
                "title": {"text": f"Model comparison ({metric})"},
                "barmode": "group",
                "yaxis": {"title": {"text": metric}},
            },
        }
    if "search_history" in names:
        for result in optimisations:
            search = result.get("search", {})
            if search.get("tpe_best_so_far"):
                charts["search_history"] = {
                    "data": [
                        {"type": "scatter", "mode": "lines+markers", "name": "TPE", "y": search["tpe_best_so_far"]},
                        {
                            "type": "scatter",
                            "mode": "lines+markers",
                            "name": "Random search",
                            "y": search["random_best_so_far"],
                        },
                    ],
                    "layout": {
                        "title": {"text": f"Best validation {search.get('metric')} so far"},
                        "xaxis": {"title": {"text": "trial"}},
                    },
                }
    if "replication" in names:
        traces = []
        for experiment in experiments:
            if experiment.kind == "replication" and final is not None:
                values = [r.metrics["test"][final.primary_metric] for r in experiment.runs if r.metrics.get("test")]
                if values:
                    traces.append({"type": "box", "name": experiment.search.get("source", experiment.key), "y": values})
        if traces:
            charts["replication"] = {
                "data": traces,
                "layout": {"title": {"text": "Test metric across replication splits"}},
            }
    return charts


def _package(
    workflow: m.Workflow,
    dataset: m.Dataset | None,
    experiments: list[m.Experiment],
    final: EvaluationReport | None,
    reviews: list[ReviewReport],
    markdown: str,
) -> dict[str, str]:
    files: dict[str, str] = {"report.md": markdown}
    if final is not None:
        files["evaluation.json"] = final.model_dump_json(indent=1)
    if reviews:
        files["review.json"] = json.dumps([r.model_dump(mode="json") for r in reviews], indent=1)
    if dataset is not None:
        files["dataset.json"] = json.dumps(
            {
                "name": dataset.name,
                "kind": dataset.kind,
                "sha256": dataset.checksum,
                "target": dataset.target,
                "generator": dataset.generator,
                "rows": dataset.n_rows,
            },
            indent=1,
        )
    for name in ("Dockerfile", "requirements.txt"):
        path = REPO_ROOT / "experiment-sandbox" / name
        if path.exists():
            files[f"sandbox/{name}"] = path.read_text()
    for experiment in experiments:
        for run in experiment.runs:
            if run.reused_from_id is not None:
                continue
            base = f"runs/{experiment.key}/{run.id}"
            for artifact in run.artifacts:
                if artifact.kind in ("code", "config", "metrics", "environment"):
                    path = Path(artifact.path)
                    if path.exists():
                        files[f"{base}/{artifact.name}"] = path.read_text()
    regenerate = (
        "The dataset is synthetic. Regenerate it with:\n\n"
        '    python -c "from app.experiments.datasets import generate_frame; '
        f"generate_frame('{dataset.generator.get('preset')}', {dataset.generator.get('seed')}, {dataset.generator.get('n_rows')})"
        ".to_csv('dataset.csv', index=False)\"\n\n(run from `backend/`), then check that its SHA-256 matches `dataset.json`.\n"
        if dataset is not None and dataset.generator
        else "Place the original dataset at `dataset.csv` and check that its SHA-256 matches `dataset.json`.\n"
    )
    files["README.md"] = (
        f"# Reproducibility package for workflow {workflow.id}\n\n"
        "Contents: the report, evaluation and review records, the sandbox image definition, and for every "
        "executed run its generated script, configuration, metrics and environment.\n\n"
        "## Re-running an experiment\n\n"
        "1. Build the sandbox image: `docker build -t aegis-sandbox:0.1 sandbox/`\n"
        f"2. {regenerate}\n"
        "3. Run a script with the same isolation AEGIS uses:\n\n"
        "       mkdir -p out && chmod 777 out\n"
        "       docker run --rm --network none --read-only --tmpfs /tmp --cap-drop ALL \\\n"
        "         --security-opt no-new-privileges --user 65534:65534 --cpus 1 --memory 1g \\\n"
        '         -v "$PWD/runs/<experiment>/<run>":/code:ro -v "$PWD/dataset.csv":/data/dataset.csv:ro \\\n'
        '         -v "$PWD/out":/out aegis-sandbox:0.1 /code/experiment.py\n\n'
        "4. Compare `out/metrics.json` with the stored `metrics.json`.\n"
    )
    return files
