"""Docker sandbox integration tests (skipped without the image) and benchmark unit tests."""

from __future__ import annotations

import json

import pytest

from app.benchmarks import configs, graders, report
from app.benchmarks.tasks import CATEGORIES, load_tasks
from app.execution.base import ExecutionRequest
from app.execution.docker_sandbox import DockerSandbox
from app.experiments.datasets import generate_frame
from app.experiments.templates import render_script
from app.schemas.contracts import ExperimentSpec

_AVAILABLE, _REASON = DockerSandbox().available()
needs_docker = pytest.mark.skipif(not _AVAILABLE, reason=f"docker sandbox unavailable: {_REASON}")


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    # The workspace must be under a path Docker can mount; the test data dir is.
    from app.config import get_settings

    root = get_settings().workspaces_dir / "sandbox-tests"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "data.csv"
    generate_frame("synthetic_imbalanced", seed=9, n_rows=1200).to_csv(path, index=False)
    return root, path


def run(root, path, name: str, code: str, timeout: int | None = None):
    return DockerSandbox().run(
        ExecutionRequest(code=code, dataset_path=path, output_dir=root / name / "out", timeout_s=timeout)
    )


@needs_docker
@pytest.mark.docker
def test_real_experiment_runs_and_reproduces(dataset) -> None:
    root, path = dataset
    spec = ExperimentSpec(key="baseline", name="Baseline", kind="baseline", model="hist_gb", target="target", seed=1)
    first = run(root, path, "a", render_script(spec))
    assert first.ok and not first.simulated, first.stderr
    second = run(root, path, "b", render_script(spec))
    a = json.loads((root / "a" / "out" / "metrics.json").read_text())
    b = json.loads((root / "b" / "out" / "metrics.json").read_text())
    assert a["test"] == b["test"] and 0 < a["test"]["pr_auc"] <= 1
    assert a["test_index_sha256"] == b["test_index_sha256"]
    assert (root / "a" / "out" / "predictions.csv").exists() and second.ok


@needs_docker
@pytest.mark.docker
def test_sandbox_isolation(dataset) -> None:
    root, path = dataset
    probe = """
import os, socket
def attempt(label, fn):
    try:
        fn(); print(label, "ALLOWED")
    except Exception as exc:
        print(label, "blocked", type(exc).__name__)
attempt("network", lambda: socket.create_connection(("1.1.1.1", 53), 2))
attempt("dataset_write", lambda: open("/data/dataset.csv", "a"))
attempt("code_write", lambda: open("/code/x.py", "w"))
attempt("root_write", lambda: open("/usr/x", "w"))
attempt("output_write", lambda: open("/out/ok.txt", "w").write("x"))
print("uid", os.getuid())
print("secrets", [k for k in os.environ if "KEY" in k.upper() and "GPG" not in k or "AEGIS" in k.upper()])
"""
    result = run(root, path, "probe", probe)
    out = result.stdout
    assert "network blocked" in out and "dataset_write blocked" in out
    assert "code_write blocked" in out and "root_write blocked" in out
    assert "output_write ALLOWED" in out and "uid 65534" in out and "secrets []" in out


@needs_docker
@pytest.mark.docker
def test_sandbox_enforces_time_and_memory_limits(dataset) -> None:
    root, path = dataset
    looped = run(root, path, "loop", "while True: pass", timeout=3)
    assert looped.timed_out and not looped.ok and looped.duration_s < 15
    hungry = run(root, path, "mem", "x = bytearray(3 * 1024**3); print(len(x))", timeout=60)
    assert not hungry.ok


def test_benchmark_suite_definition() -> None:
    tasks = load_tasks()
    assert len(tasks) >= 30
    assert {t.category for t in tasks} == set(CATEGORIES)
    assert all(t.grader in ("expectations", "graph_validation") for t in tasks)
    assert {t.executor for t in tasks if t.category == "code_execution"} == {"docker"}
    names = [c.name for c in configs.SYSTEMS]
    assert names == ["single_agent", "fixed_team", "dynamic_team", "adaptive_aegis"]
    full = configs.ALL["adaptive_aegis"]
    for ablation in configs.ABLATIONS:  # each ablation differs from D in exactly one switch
        changed = [k for k in ("routing", "dynamic_agents", "memory", "review", "adaptive_allocation")
                   if getattr(ablation, k) != getattr(full, k)]  # fmt: skip
        assert len(changed) == 1, ablation.name


def test_graph_validation_grader_scores_the_validator() -> None:
    grade = graders.graph_validation()
    assert grade.score == 1.0 and len(grade.checks) == 7


def test_benchmark_aggregation_reports_intervals_only_with_enough_seeds() -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace

    def row(name: str, seed: int, correctness: float) -> SimpleNamespace:
        metrics = {m["key"]: None for m in configs.METRICS} | {"correctness": correctness, "completion_rate": 1.0}
        per_task = [{"task_id": "t1", "category": "planning", "score": correctness, "completed": True}]
        return SimpleNamespace(configuration=name, seed=seed, metrics=metrics, per_task=per_task,
                               environment={}, started_at=datetime.now(UTC))  # fmt: skip

    rows = [row("adaptive_aegis", s, 0.9 + 0.01 * s) for s in range(3)] + [row("single_agent", 0, 0.7)]
    summary = report.summarise_batch("b", rows)  # type: ignore[arg-type]
    full = summary["results"]["adaptive_aegis"]["correctness"]
    assert full["n"] == 3 and full["low"] < full["mean"] < full["high"]
    single = summary["results"]["single_agent"]["correctness"]
    assert single["n"] == 1 and single["low"] is None  # no interval from one seed
    assert summary["results"]["single_agent"]["routing_accuracy"]["mean"] is None
    diff = next(c for c in summary["comparisons"] if c["metric"] == "correctness")
    assert diff["n"] == 1 and diff["low"] is None and diff["mean"] == pytest.approx(0.2)
    text = report.markdown(summary | {"environment": {}}, [], ["limit"])
    assert "no statistical significance is claimed" in text and "n/a" in text
