from __future__ import annotations

from typing import Any

from app.agents.runtime import SkillContext, skill
from app.agents.skills import common
from app.database import models as m
from app.experiments import datasets
from app.schemas.contracts import (
    DatasetReport,
    ExperimentResult,
    ExperimentSpec,
    LeakageFinding,
    LeakageReport,
    RunSummary,
)
from app.schemas.enums import MemoryKind, RunStatus, Severity
from app.schemas.enums import TaskCategory as C

DEFAULT_TRIALS = 6
DEFAULT_REPLICATION_SPLITS = 5


def summarise(run: m.ExperimentRun) -> RunSummary:
    return RunSummary(
        run_id=str(run.id),
        seed=run.seed,
        status=run.status,
        metrics={k: run.metrics.get(k) for k in ("train", "val", "test", "threshold") if k in run.metrics},
        duration_s=round(run.duration_s, 3),
        simulated=run.simulated,
        reused=run.reused_from_id is not None,
        trial_number=run.trial_number,
        sampler=run.sampler,
        config=run.config,
    )


@skill(C.DATASET_PREP)
def dataset_prep(ctx: SkillContext) -> DatasetReport:
    project = ctx.project
    if project.dataset_id is None:
        cfg = ctx.workflow.config.get("dataset", {})
        dataset = datasets.create_synthetic(
            ctx.session,
            preset=cfg.get("preset", "synthetic_imbalanced"),
            seed=int(cfg.get("seed", 7)),
            n_rows=cfg.get("n_rows"),
        )
        project.dataset_id = dataset.id
        ctx.session.flush()
    dataset = ctx.session.get_one(m.Dataset, project.dataset_id)
    datasets.load_frame(dataset)  # verifies the checksum
    profile = dataset.profile
    if len(profile["class_counts"]) != 2:
        raise ValueError("dataset must contain both classes")
    synthetic = dataset.kind == "synthetic"
    return DatasetReport(
        dataset_id=str(dataset.id),
        name=dataset.name,
        checksum=dataset.checksum,
        n_rows=dataset.n_rows,
        n_features=dataset.n_features,
        target=dataset.target,
        positive_rate=profile["positive_rate"],
        missing_fraction=profile["missing_fraction"],
        feature_types=profile["feature_types"],
        synthetic=synthetic,
        split_protocol="stratified 60/20/20 train/validation/test, fixed split seed",
        notes=(
            ["Synthetic data: results describe this generator, not any real population."]
            if synthetic
            else ["User-provided data: no claims are made about how it was collected."]
        ),
    )


@skill(C.DATA_QUALITY)
def data_quality(ctx: SkillContext) -> LeakageReport:
    report = LeakageReport.model_validate(ctx.tool("leakage_audit", depth=ctx.param("leakage_depth", "quick")))
    dataset = common.dataset(ctx)
    remembered = ctx.tool(
        "memory_search",
        query=f"leakage {dataset.name}",
        kinds=[MemoryKind.SEMANTIC],
        k=20,
        meta_filter={"type": "leakage", "dataset_checksum": dataset.checksum},
    )
    known = set(report.excluded_features)
    columns = set(dataset.profile["columns"])
    extra = []
    for hit in remembered:
        feature = hit["meta"].get("feature")
        if feature in columns and feature not in known:
            known.add(feature)
            extra.append(
                LeakageFinding(
                    check="memory_recall",
                    severity=Severity.CRITICAL,
                    feature=feature,
                    detail=f"flagged as leaking in an earlier workflow on this dataset (memory item {hit['id']})",
                )
            )
    if extra:
        report = report.model_copy(
            update={
                "findings": [*report.findings, *extra],
                "excluded_features": sorted(known),
                "checks_run": [*report.checks_run, "memory_recall"],
            }
        )
    return report


@skill(C.EXPERIMENT)
def experiment(ctx: SkillContext) -> ExperimentResult:
    spec = ExperimentSpec.model_validate(ctx.task.input["spec"])
    run = ctx.tool(
        "sandbox_run",
        spec=spec,
        generation=int(ctx.task.input.get("generation", 0)),
        hypothesis_key=spec.hypothesis_key,
    )
    if run.status != RunStatus.SUCCEEDED:
        raise RuntimeError(f"experiment '{spec.key}' {run.status}: {(run.error or '')[-300:]}")
    return ExperimentResult(
        experiment_key=spec.key,
        experiment_id=str(run.experiment_id),
        kind=spec.kind,
        runs=[summarise(run)],
        best_run_id=str(run.id),
        best_spec=spec.model_dump(mode="json"),
    )


def _warm_start(ctx: SkillContext, family: str) -> tuple[dict[str, Any] | None, str | None]:
    if not ctx.param("warm_start", False):
        return None, None
    hits = ctx.tool(
        "memory_search",
        query=f"best hyperparameters {family}",
        kinds=[MemoryKind.PROCEDURAL],
        k=1,
        meta_filter={"type": "best_params", "model": family},
    )
    if not hits:
        return None, None
    return hits[0]["meta"].get("params"), hits[0]["id"]


@skill(C.OPTIMIZATION)
def optimization(ctx: SkillContext) -> ExperimentResult:
    generation = int(ctx.task.input.get("generation", 0))
    metric = common.charter(ctx).primary_metric
    found, _ = common.entries(ctx, generation, metric)
    found = [e for e in found if e.experiment.kind in ("baseline", "candidate")]
    if not found:
        raise RuntimeError("no completed experiment to optimise")
    best = max(found, key=lambda e: (e.metric("val", metric), e.key))
    family = best.run.config["model"]
    allocated = ctx.workflow.config.get("allocation", {}).get("optimization_trials")
    trials = int(allocated if allocated is not None else ctx.budget.get("optuna_trials", DEFAULT_TRIALS))
    trials = max(1, min(trials, int(ctx.param("max_trials", trials))))
    base = best.spec().model_copy(
        update={
            "key": f"g{generation}_opt_{family}",
            "name": f"Optimised {family}",
            "kind": "optimization",
            "hypothesis_key": None,
        }
    )
    warm, warm_id = _warm_start(ctx, family)
    seed = int(ctx.workflow.config.get("search_seed", 0))
    tpe_runs, tpe_curve = ctx.tool(
        "hyperparameter_search",
        base_spec=base.model_copy(update={"name": f"Optimised {family} (TPE)"}),
        experiment_key=f"g{generation}_opt_{family}_tpe",
        sampler="tpe",
        n_trials=trials,
        seed=seed,
        metric=metric,
        warm_start=warm,
        generation=generation,
    )
    random_runs, random_curve = ctx.tool(
        "hyperparameter_search",
        base_spec=base.model_copy(update={"name": f"Optimised {family} (random search)"}),
        experiment_key=f"g{generation}_opt_{family}_random",
        sampler="random",
        n_trials=trials,
        seed=seed,
        metric=metric,
        generation=generation,
    )
    ok = [r for r in (*tpe_runs, *random_runs) if r.status == RunStatus.SUCCEEDED]
    if not ok:
        raise RuntimeError("every optimisation trial failed")
    top = max(ok, key=lambda r: float(r.metrics["val"][metric]))
    untuned = best.metric("val", metric)
    return ExperimentResult(
        experiment_key=f"g{generation}_opt_{family}_tpe",
        experiment_id=str(top.experiment_id),
        kind="optimization",
        runs=[summarise(r) for r in (*tpe_runs, *random_runs)],
        best_run_id=str(top.id),
        best_spec={**top.config, "model": family},
        search={
            "family": family,
            "metric": metric,
            "trials_per_sampler": trials,
            "untuned_val": untuned,
            "tpe_best_so_far": tpe_curve,
            "random_best_so_far": random_curve,
            "tpe_best": max(tpe_curve) if tpe_curve else None,
            "random_best": max(random_curve) if random_curve else None,
            "improvement_over_untuned": float(top.metrics["val"][metric]) - untuned,
            "warm_start_memory_id": warm_id,
            "best_sampler": top.sampler,
        },
        notes=["Trials are selected on the validation partition; the test partition is not used during search."],
    )


@skill(C.REPLICATION)
def replication(ctx: SkillContext) -> ExperimentResult:
    generation = int(ctx.task.input.get("generation", 0))
    metric = common.charter(ctx).primary_metric
    keys: list[str] = list(ctx.task.input["keys"])
    allocated = ctx.workflow.config.get("allocation", {}).get("replication_splits")
    splits = int(
        ctx.task.input.get("n_splits") or allocated or ctx.budget.get("replication_splits", DEFAULT_REPLICATION_SPLITS)
    )
    by_key = {e.key: e for e in common.entries(ctx, generation, metric)[0]}
    missing = [k for k in keys if k not in by_key]
    if missing:
        raise RuntimeError(f"cannot replicate unknown experiments: {missing}")
    runs: list[m.ExperimentRun] = []
    notes: list[str] = []
    for key in keys:
        source = by_key[key].spec()
        for index in range(1, splits + 1):
            spec = source.model_copy(
                update={
                    "key": f"rep_{key}"[:60],
                    "name": f"Replication of {source.name}",
                    "kind": "replication",
                    "split_seed": source.split_seed + index,
                    "seed": index,
                }
            )
            run = ctx.tool("sandbox_run", spec=spec, kind="replication", generation=generation, source=key)
            runs.append(run)
            if run.status != RunStatus.SUCCEEDED:
                notes.append(f"{key} split {index} {run.status}")
    ok = [r for r in runs if r.status == RunStatus.SUCCEEDED]
    if len(ok) < 2 * len(keys):
        raise RuntimeError("too few successful replication runs for a comparison")
    return ExperimentResult(
        experiment_key=f"rep_{keys[0]}"[:60],
        experiment_id=str(runs[0].experiment_id),
        kind="replication",
        runs=[summarise(r) for r in runs],
        best_run_id=None,
        search={"keys": keys, "n_splits": splits},
        notes=notes,
    )
