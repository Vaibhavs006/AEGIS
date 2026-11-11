"""Aggregation of benchmark runs and the Markdown report."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.benchmarks import configs
from app.database import models as m
from app.evaluation.metrics import mean_ci

METRIC_KEYS = [metric["key"] for metric in configs.METRICS]


def summarise_batch(batch_id: str, runs: list[m.BenchmarkRun]) -> dict[str, Any]:
    """Per-configuration means with t-intervals over seeds, plus paired differences vs D."""
    by_config: dict[str, list[m.BenchmarkRun]] = {}
    for run in runs:
        by_config.setdefault(run.configuration, []).append(run)
    results: dict[str, dict[str, Any]] = {}
    by_category: dict[str, dict[str, Any]] = {}
    for name, rows in by_config.items():
        results[name] = {
            key: mean_ci([r.metrics[key] for r in rows if r.metrics.get(key) is not None]) for key in METRIC_KEYS
        }
        categories: dict[str, dict[str, list[float]]] = {}
        for row in rows:
            for task in row.per_task:
                if task.get("skipped"):
                    continue
                bucket = categories.setdefault(task["category"], {"score": [], "completed": []})
                bucket["score"].append(float(task["score"]))
                bucket["completed"].append(float(task["completed"]))
        by_category[name] = {
            cat: {"correctness": float(np.mean(v["score"])), "completion_rate": float(np.mean(v["completed"])),
                  "n": len(v["score"])}
            for cat, v in categories.items()
        }  # fmt: skip
    comparisons = []
    reference = "adaptive_aegis"
    if reference in by_config:
        ref = {r.seed: r for r in by_config[reference]}
        for name, rows in by_config.items():
            if name == reference:
                continue
            for key in ("correctness", "completion_rate", "failure_recovery_rate", "routing_accuracy",
                        "sandbox_runs", "latency_s"):  # fmt: skip
                diffs = [
                    ref[r.seed].metrics[key] - r.metrics[key]
                    for r in rows
                    if r.seed in ref and r.metrics.get(key) is not None and ref[r.seed].metrics.get(key) is not None
                ]
                if diffs:
                    comparisons.append({"a": reference, "b": name, "metric": key, **mean_ci(diffs),
                                        "method": "paired t-interval over seeds"})  # fmt: skip
    first = min(runs, key=lambda r: r.started_at)
    skipped = sorted({t["task_id"] for r in runs for t in r.per_task if t.get("skipped")})
    return {
        "batch_id": batch_id,
        "started_at": first.started_at.isoformat(),
        "seeds": sorted({r.seed for r in runs}),
        "configurations": sorted(by_config, key=lambda n: list(configs.ALL).index(n) if n in configs.ALL else 99),
        "n_runs": len(runs),
        "environment": first.environment,
        "results": results,
        "by_category": by_category,
        "comparisons": comparisons,
        "skipped_tasks": skipped,
    }


def _cell(stat: dict[str, Any], digits: int = 3) -> str:
    if stat.get("mean") is None:
        return "n/a"
    if stat.get("low") is None:
        return f"{stat['mean']:.{digits}f}"
    return f"{stat['mean']:.{digits}f} [{stat['low']:.{digits}f}, {stat['high']:.{digits}f}]"


def markdown(summary: dict[str, Any], tasks: list[dict[str, Any]], limitations: list[str]) -> str:
    env = summary["environment"]
    lines = [
        "# AEGIS benchmark report",
        "",
        f"- Batch: `{summary['batch_id']}` started {summary['started_at']}",
        f"- Suite: {env.get('suite')} v{env.get('suite_version')}, {len(tasks)} tasks",
        f"- Seeds: {summary['seeds']} ({len(summary['seeds'])} per configuration)",
        f"- LLM provider: `{env.get('provider')}`; sandbox available: {env.get('docker_available')}",
        f"- Python {env.get('python')}, scikit-learn {env.get('scikit_learn')}, platform {env.get('platform')}",
        f"- Git commit: {env.get('git_commit') or 'not a git checkout'}",
        "",
        "## Methodology",
        "",
        "Every benchmark task is a small research workflow with planted ground truth, executed by the same "
        "orchestrator, agents, router, memory and reviewer as a normal run. Each (configuration, seed) pair "
        "runs the whole suite in a fresh database, in a fixed task order, so routing feedback and memory "
        "accumulate only within that pair. All configurations receive the same tasks, datasets, seeds and "
        "sandbox-run budgets. The adaptive configurations first run a routing warm-up on separate training "
        "tasks with forced exploration; its cost is excluded from the table and reported in the batch record.",
        "",
        "Cells show the mean over seeds with a 95% t-interval in brackets. With few seeds these intervals are "
        "wide, and no statistical significance is claimed.",
        "",
        "## Limitations",
        "",
        *[f"- {item}" for item in limitations],
        "",
        "## Configurations",
        "",
        "| Name | Routing | Dynamic agents | Memory | Review | Adaptive allocation |",
        "|---|---|---|---|---|---|",
    ]
    for name in summary["configurations"]:
        cfg = configs.ALL[name]
        lines.append(
            f"| {cfg.label} (`{name}`) | {cfg.routing} | {cfg.dynamic_agents} | {cfg.memory} | {cfg.review} | "
            f"{cfg.adaptive_allocation} |"
        )
    for title, kind in (("Systems", "system"), ("Ablations (relative to D)", "ablation")):
        names = [n for n in summary["configurations"] if configs.ALL[n].kind == kind or n == "adaptive_aegis"]
        if len(names) < 2:
            continue
        lines += ["", f"## Results: {title}", "", "| Metric | " + " | ".join(configs.ALL[n].label for n in names) + " |",
                  "|---|" + "---|" * len(names)]  # fmt: skip
        for metric in configs.METRICS:
            digits = 1 if metric["key"] in ("tokens", "latency_s") else 3
            cells = [_cell(summary["results"][n][metric["key"]], digits) for n in names]
            arrow = "higher is better" if metric["higher_is_better"] else "lower is better"
            lines.append(f"| {metric['label']} ({arrow}) | " + " | ".join(cells) + " |")
    lines += ["", "## Correctness by task category", ""]
    names = summary["configurations"]
    categories = sorted({c for n in names for c in summary["by_category"].get(n, {})})
    lines += ["| Category | " + " | ".join(configs.ALL[n].label for n in names) + " |", "|---|" + "---|" * len(names)]
    for category in categories:
        cells = [
            f"{summary['by_category'][n][category]['correctness']:.2f}"
            if category in summary["by_category"].get(n, {})
            else "n/a"
            for n in names
        ]
        lines.append(f"| {category} | " + " | ".join(cells) + " |")
    if summary["comparisons"]:
        lines += ["", "## Paired differences (D minus other configuration)", "",
                  "| Compared with | Metric | Mean difference | 95% interval | Seeds |", "|---|---|---|---|---|"]  # fmt: skip
        for cmp in summary["comparisons"]:
            interval = f"[{cmp['low']:.3f}, {cmp['high']:.3f}]" if cmp.get("low") is not None else "n/a (one seed)"
            lines.append(
                f"| {configs.ALL[cmp['b']].label} | {cmp['metric']} | {cmp['mean']:+.3f} | {interval} | {cmp['n']} |"
            )
    if summary["skipped_tasks"]:
        lines += ["", "## Skipped tasks", "", "These tasks need the Docker sandbox, which was unavailable; they are "
                  "excluded from every aggregate: " + ", ".join(f"`{t}`" for t in summary["skipped_tasks"]) + "."]  # fmt: skip
    lines += ["", "## Task definitions", "", "| ID | Category | Grader | Executor | Title |", "|---|---|---|---|---|"]
    lines += [f"| `{t['id']}` | {t['category']} | {t['grader']} | {t['executor']} | {t['title']} |" for t in tasks]
    lines += ["", "## Reproduction", "", "```", "make sandbox          # build the sandbox image (code-execution tasks)",
              f"cd backend && python -m app.benchmarks.cli --seeds {' '.join(map(str, summary['seeds']))}", "```", ""]  # fmt: skip
    return "\n".join(lines)
