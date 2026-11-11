"""Helpers shared by skills."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select

from app.agents.runtime import SkillContext
from app.database import models as m
from app.schemas.contracts import ExperimentSpec, ProjectCharter
from app.schemas.enums import ExperimentKind, RunStatus

COMPARED_KINDS = (ExperimentKind.BASELINE, ExperimentKind.CANDIDATE, ExperimentKind.OPTIMIZATION)


@dataclass(frozen=True)
class Entry:
    experiment: m.Experiment
    run: m.ExperimentRun

    @property
    def key(self) -> str:
        return self.experiment.key

    def spec(self) -> ExperimentSpec:
        base = self.experiment.spec
        return ExperimentSpec.model_validate(
            {
                **self.run.config,
                "key": base["key"],
                "name": self.experiment.name,
                "kind": base["kind"],
                "hypothesis_key": base.get("hypothesis_key"),
            }
        )

    def metric(self, split: str, name: str) -> float:
        return float(self.run.metrics[split][name])


def charter(ctx: SkillContext) -> ProjectCharter:
    return ProjectCharter.model_validate(ctx.workflow.charter)


def dataset(ctx: SkillContext) -> m.Dataset:
    project = ctx.project
    if project.dataset_id is None:
        raise RuntimeError("dataset preparation has not completed")
    return ctx.session.get_one(m.Dataset, project.dataset_id)


def experiments(ctx: SkillContext, generation: int, kinds: tuple[str, ...] = COMPARED_KINDS) -> list[m.Experiment]:
    return list(
        ctx.session.scalars(
            select(m.Experiment)
            .where(
                m.Experiment.workflow_id == ctx.workflow.id,
                m.Experiment.generation == generation,
                m.Experiment.kind.in_(kinds),
            )
            .order_by(m.Experiment.created_at, m.Experiment.key)
        )
    )


def representative_run(experiment: m.Experiment, metric: str) -> m.ExperimentRun | None:
    """The run that stands for an experiment: the best validation trial of a search,
    otherwise the first successful run."""
    ok = [r for r in experiment.runs if r.status == RunStatus.SUCCEEDED]
    if not ok:
        return None
    if experiment.kind == ExperimentKind.OPTIMIZATION:
        return max(ok, key=lambda r: (float(r.metrics["val"][metric]), -(r.trial_number or 0)))
    return min(ok, key=lambda r: r.started_at)


def entries(ctx: SkillContext, generation: int, metric: str) -> tuple[list[Entry], list[str]]:
    """Comparable experiments of a generation and the keys of those without a usable run."""
    found: list[Entry] = []
    failed: list[str] = []
    for experiment in experiments(ctx, generation):
        run = representative_run(experiment, metric)
        if run is None:
            failed.append(experiment.key)
        else:
            found.append(Entry(experiment, run))
    return found, failed


def replications(ctx: SkillContext, generation: int) -> dict[str, m.Experiment]:
    """Replication experiments keyed by the experiment they replicate."""
    reps = experiments(ctx, generation, kinds=(ExperimentKind.REPLICATION,))
    return {r.search["source"]: r for r in reps if r.search.get("source")}
