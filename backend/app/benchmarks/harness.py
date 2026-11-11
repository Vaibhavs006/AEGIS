"""Benchmark harness. Each (configuration, seed) pair runs the suite in its own process and
scratch database through the same orchestrator a normal run uses."""

from __future__ import annotations

import contextlib
import json
import os
import platform
import subprocess
import time
import uuid
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np

from app.config import REPO_ROOT

OBJECTIVE = (
    "Investigate whether different machine-learning approaches can improve classification "
    "performance on a highly imbalanced dataset and report reproducibly."
)
ROUTING_TOLERANCE = 0.02  # reward difference treated as a tie between agents
WARMUP_ROUNDS = 4  # workflows per training task; with two arms each arm is tried twice
# Training tasks for the routing warm-up. They use dataset seeds disjoint from the suite.
WARMUP_TASKS: list[dict[str, Any]] = [
    {"stages": ["data_quality"], "preset": "synthetic_imbalanced_nonlinear_leak", "request": ["dataset_quality_specialist"], "budget": {}},
    {"stages": ["data_quality"], "preset": "synthetic_imbalanced", "request": ["dataset_quality_specialist"], "budget": {}},
    {"stages": ["optimization"], "preset": "synthetic_imbalanced", "request": ["optimization_specialist"],
     "budget": {"max_hypotheses": 2, "optuna_trials": 4}},
    {"stages": ["evaluation"], "preset": "synthetic_imbalanced", "request": ["statistical_analysis_specialist"],
     "budget": {"max_hypotheses": 3, "optuna_trials": 0}},
]  # fmt: skip


def _bind(database: Path, data_dir: Path) -> None:
    """Point this process at a scratch database and artifact directory."""
    os.environ["AEGIS_DATABASE_URL"] = f"sqlite:///{database}"
    os.environ["AEGIS_DATA_DIR"] = str(data_dir)
    os.environ["AEGIS_LLM_PROVIDER"] = os.environ.get("AEGIS_BENCHMARK_PROVIDER", "mock")
    from app.config import get_settings
    from app.database.base import create_all, reset_engine
    from app.logging import configure_logging

    get_settings.cache_clear()
    get_settings()
    reset_engine()
    create_all()
    configure_logging()
    import logging

    import structlog

    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.ERROR))


def _run_workflow(
    *, name: str, objective: str, overrides: dict[str, Any], preset: str, project_id: uuid.UUID | None = None
) -> tuple[uuid.UUID, uuid.UUID, float]:
    from app.database.base import session_scope
    from app.orchestration.workflow import run_workflow
    from app.services.workflows import create_project, create_workflow

    with session_scope() as session:
        if project_id is None:
            project = create_project(session, name=name, objective=objective, constraints={"dataset_preset": preset})
        else:
            from app.database import models as m

            project = session.get_one(m.Project, project_id)
        workflow = create_workflow(session, project, overrides)
        ids = (project.id, workflow.id)
    started = time.perf_counter()
    with contextlib.suppress(Exception):
        run_workflow(ids[1])
    return ids[0], ids[1], time.perf_counter() - started


def _usage(workflow_id: uuid.UUID) -> dict[str, float]:
    from sqlalchemy import func, select

    from app.database import models as m
    from app.database.base import session_scope
    from app.experiments.tracker import runs_used
    from app.orchestration.finalize import usage_summary

    with session_scope() as session:
        workflow = session.get_one(m.Workflow, workflow_id)
        usage = usage_summary(session, workflow)
        done = session.scalar(
            select(func.count())
            .select_from(m.Task)
            .where(m.Task.workflow_id == workflow_id, m.Task.status == "succeeded")
        )
        return {
            "llm_calls": usage["llm_calls"],
            "tokens": usage["input_tokens"] + usage["output_tokens"],
            "cost_usd": usage["cost_usd"],
            "messages": usage["messages"],
            "succeeded_tasks": int(done or 0),
            "sandbox_runs": runs_used(session, workflow_id),
        }


def _overrides(config: Any, task: Any, seed: int, index: int, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    base = config.overrides()
    return {
        **base,
        "executor": task.executor,
        "budget": {"max_hypotheses": 3, "optuna_trials": 2, "replication_splits": 3, **task.budget},
        "limits": task.limits,
        # Every task gets its own dataset so memory cannot carry over between tasks.
        "dataset": {**task.dataset, "seed": 1000 * (seed + 1) + index},
        "split_seed": 42 + seed,
        "search_seed": seed,
        "stages": task.stages if task.stages != "full" else None,
        "request_specialists": task.request_specialists,
        "faults": task.faults,
        **(extra or {}),
    }


def warm_up_routing(seed: int) -> dict[str, Any]:
    """Collect routing rewards by forced exploration on training tasks, then clear memory."""
    from sqlalchemy import delete, func, select

    from app.benchmarks import configs
    from app.database import models as m
    from app.database.base import session_scope

    config = configs.ALL["adaptive_aegis"]
    started = time.perf_counter()
    count = 0
    for index, spec in enumerate(WARMUP_TASKS):
        for round_no in range(WARMUP_ROUNDS):
            overrides = {
                **config.overrides(),
                "routing": "explore",
                "executor": "mock",
                "budget": {"max_hypotheses": 3, "optuna_trials": 2, "replication_splits": 3, **spec["budget"]},
                "dataset": {"n_rows": 1500, "seed": 900_000 + 1000 * seed + 10 * index + round_no},
                "split_seed": 42 + seed,
                "search_seed": seed + round_no,
                "stages": spec["stages"],
                "request_specialists": spec["request"],
            }
            overrides["features"] = {**overrides["features"], "memory": False}
            _run_workflow(
                name=f"warmup-{index}-{round_no}", objective=OBJECTIVE, overrides=overrides, preset=spec["preset"]
            )
            count += 1
    with session_scope() as session:
        session.execute(delete(m.MemoryItem))
        feedback = int(session.scalar(select(func.count()).select_from(m.RoutingFeedback)) or 0)
    return {"workflows": count, "feedback": feedback, "seconds": time.perf_counter() - started}


def compute_oracle(seed: int, batch_dir: str) -> dict[str, dict[str, float]]:
    """For each delegation task, the measured reward of every capable agent (forced routing)."""
    from sqlalchemy import select

    from app.benchmarks import configs
    from app.benchmarks.tasks import load_tasks

    root = Path(batch_dir)
    _bind(root / f"oracle-{seed}.db", root / f"oracle-{seed}")
    from app.database import models as m
    from app.database.base import session_scope
    from app.routing.router import eligible_instances

    config = configs.ALL["dynamic_team"]
    tasks = load_tasks()
    rewards: dict[str, dict[str, float]] = {}
    for index, task in enumerate(tasks):
        if task.category != "task_delegation":
            continue
        category = task.expect["agent_for"]
        # First run discovers which agents are capable; then each is forced in turn.
        _, wid, _ = _run_workflow(name=task.id, objective=task.objective, preset=task.dataset["preset"],
                                  overrides=_overrides(config, task, seed, index))  # fmt: skip
        with session_scope() as session:
            arms = sorted(i.name for i in eligible_instances(session, wid, category))
        rewards[task.id] = {}
        for arm in arms:
            _, forced, _ = _run_workflow(
                name=f"{task.id}:{arm}", objective=task.objective, preset=task.dataset["preset"],
                overrides=_overrides(config, task, seed, index, {"forced_agents": {category: arm}}),
            )  # fmt: skip
            with session_scope() as session:
                feedback = session.scalar(
                    select(m.RoutingFeedback).where(
                        m.RoutingFeedback.workflow_id == forced, m.RoutingFeedback.task_category == category
                    )
                )
                rewards[task.id][arm] = float(feedback.reward) if feedback else 0.0
    return rewards


def run_pair(
    config_name: str, seed: int, batch_dir: str, categories: list[str] | None, docker_ok: bool,
    oracle: dict[str, dict[str, float]],
) -> dict[str, Any]:  # fmt: skip
    from app.benchmarks import configs, graders
    from app.benchmarks.tasks import load_tasks

    root = Path(batch_dir)
    _bind(root / f"{config_name}-{seed}.db", root / f"{config_name}-{seed}")
    from app.database import models as m
    from app.database.base import session_scope

    config = configs.ALL[config_name]
    started = time.perf_counter()
    warmup = warm_up_routing(seed) if config.routing == "linucb" else None
    per_task: list[dict[str, Any]] = []
    for index, task in enumerate(load_tasks()):
        if categories and task.category not in categories:
            continue
        record: dict[str, Any] = {"task_id": task.id, "category": task.category, "executor": task.executor}
        if task.executor == "docker" and not docker_ok:
            per_task.append({**record, "skipped": "docker sandbox unavailable"})
            continue
        if task.grader == "graph_validation":
            grade = graders.graph_validation()
            per_task.append({**record, "completed": True, "score": grade.score, "checks": grade.checks, "latency_s": 0.0,
                             "llm_calls": 0, "tokens": 0, "cost_usd": 0.0, "messages": 0, "succeeded_tasks": 0,
                             "sandbox_runs": 0})  # fmt: skip
            continue
        episodes: list[dict[str, Any]] = []
        project_id: uuid.UUID | None = None
        for _episode in range(task.episodes):
            project_id, workflow_id, wall = _run_workflow(
                name=task.id, objective=task.objective, preset=task.dataset["preset"],
                overrides=_overrides(config, task, seed, index), project_id=project_id,
            )  # fmt: skip
            usage = _usage(workflow_id)  # measured before grading, which may re-execute runs
            with session_scope() as session:
                workflow = session.get_one(m.Workflow, workflow_id)
                grade = graders.expectations(session, workflow, task)
                episodes.append({"completed": grade.completed, "score": grade.score, "checks": grade.checks,
                                 "status": workflow.status, "error": workflow.error, **grade.extra,
                                 "latency_s": wall, **usage})  # fmt: skip
        final = episodes[-1]
        summed = {
            k: sum(e[k] for e in episodes)
            for k in ("latency_s", "llm_calls", "tokens", "cost_usd", "messages", "succeeded_tasks", "sandbox_runs")
        }
        record.update({**final, **summed, "completed": all(e["completed"] for e in episodes),
                       "score": float(np.mean([e["score"] for e in episodes]))})  # fmt: skip
        if task.injected_faults:
            record["injected_faults"] = task.injected_faults
            record["recovered"] = int(final["completed"] and final["score"] == 1.0)
        if "routed_agent" in final and task.id in oracle and oracle[task.id]:
            arms = oracle[task.id]
            best = max(sorted(arms), key=lambda a: arms[a])
            record["oracle_agent"] = best
            record["oracle_rewards"] = arms
            # Correct when the routed agent's measured reward is within tolerance of the best
            # arm's; near-ties between arms therefore count for either.
            regret = max(0.0, arms[best] - final["routed_reward"])
            record["routing_regret"] = regret
            record["routing_correct"] = int(regret <= ROUTING_TOLERANCE)
        if task.episodes == 2:
            first, second = episodes[0].get("repeat_value"), episodes[1].get("repeat_value")
            record["episode_values"] = [first, second]
            if first is not None and second is not None:
                gain = (first - second) if task.expect["repeat_metric"] == "sandbox_runs" else (second - first)
                record["repeat_improvement"] = float(np.clip(gain / max(abs(first), 1e-9), -1.0, 1.0))
        per_task.append(record)

    graded = [t for t in per_task if not t.get("skipped")]

    def mean(key: str, rows: list[dict[str, Any]] | None = None) -> float | None:
        values = [float(t[key]) for t in (rows if rows is not None else graded) if t.get(key) is not None]
        return float(np.mean(values)) if values else None

    faults = [t for t in graded if t.get("injected_faults")]
    messages = sum(t["messages"] for t in graded)
    succeeded = sum(t["succeeded_tasks"] for t in graded)
    metrics = {
        "completion_rate": mean("completed"),
        "correctness": mean("score"),
        "evidence_quality": mean("evidence_quality"),
        "reproducibility": mean("reproducibility"),
        "code_execution_success": mean(
            "code_execution_success", [t for t in graded if t["category"] == "code_execution"]
        ),
        "coordination_overhead": (messages / succeeded) if succeeded else None,
        "llm_calls": mean("llm_calls"),
        "tokens": mean("tokens"),
        "cost_usd": mean("cost_usd"),
        "latency_s": mean("latency_s"),
        "sandbox_runs": mean("sandbox_runs"),
        "failure_recovery_rate": (sum(t["recovered"] for t in faults) / sum(t["injected_faults"] for t in faults))
        if faults
        else None,
        "routing_accuracy": mean("routing_correct"),
        "routing_regret": mean("routing_regret"),
        "repeat_improvement": mean("repeat_improvement"),
    }
    return {
        "configuration": config_name,
        "seed": seed,
        "flags": config.as_dict(),
        "metrics": metrics,
        "per_task": per_task,
        "warmup": warmup,
        "wall_seconds": time.perf_counter() - started,
    }


def environment(docker_ok: bool) -> dict[str, Any]:
    import sklearn

    from app.benchmarks.tasks import SUITE_NAME, SUITE_VERSION

    try:
        commit = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5, check=False
        ).stdout.strip() or None  # fmt: skip
    except OSError:
        commit = None
    return {
        "suite": SUITE_NAME,
        "suite_version": SUITE_VERSION,
        "provider": os.environ.get("AEGIS_BENCHMARK_PROVIDER", "mock"),
        "docker_available": docker_ok,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "scikit_learn": sklearn.__version__,
        "git_commit": commit,
        "warmup_rounds": WARMUP_ROUNDS,
    }


def run_batch(
    seeds: list[int], config_names: list[str], categories: list[str] | None, workers: int, scratch: Path
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Run every (configuration, seed) pair. Returns (batch id, pair results, environment)."""
    from app.execution.docker_sandbox import DockerSandbox

    docker_ok, _ = DockerSandbox().available()
    batch_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    batch_dir = scratch / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        needs_oracle = not categories or "task_delegation" in categories
        oracle_jobs = (
            {seed: pool.submit(compute_oracle, seed, str(batch_dir)) for seed in seeds} if needs_oracle else {}
        )
        oracles = {seed: job.result() for seed, job in oracle_jobs.items()}
        (batch_dir / "oracle.json").write_text(json.dumps(oracles, indent=1))
        jobs = {
            pool.submit(run_pair, name, seed, str(batch_dir), categories, docker_ok, oracles.get(seed, {})): (
                name,
                seed,
            )
            for name in config_names
            for seed in seeds
        }
        for job in as_completed(jobs):
            name, seed = jobs[job]
            result = job.result()
            results.append(result)
            print(f"[{len(results)}/{len(jobs)}] {name} seed={seed} correctness={result['metrics']['correctness']:.3f} "
                  f"({result['wall_seconds']:.0f}s)", flush=True)  # fmt: skip
    return batch_id, results, environment(docker_ok)
