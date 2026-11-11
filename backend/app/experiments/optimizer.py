"""Hyperparameter search with Optuna. Each trial is one sandboxed execution."""

from __future__ import annotations

from typing import Any

import optuna
from sqlalchemy.orm import Session

from app.database import models as m
from app.experiments.techniques import SEARCH_SPACES
from app.experiments.tracker import BudgetExceeded, execute_run
from app.schemas.contracts import ExperimentSpec
from app.schemas.enums import RunStatus

optuna.logging.set_verbosity(optuna.logging.WARNING)
# TPE needs a few random trials before its model is useful.
TPE_STARTUP_TRIALS = 3


def make_sampler(name: str, seed: int) -> optuna.samplers.BaseSampler:
    if name == "tpe":
        return optuna.samplers.TPESampler(seed=seed, n_startup_trials=TPE_STARTUP_TRIALS)
    if name == "random":
        return optuna.samplers.RandomSampler(seed=seed)
    raise ValueError(f"unknown sampler: {name}")


def suggest(trial: optuna.trial.Trial, family: str) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for name, (kind, low, high, log) in SEARCH_SPACES[family].items():
        if kind == "int":
            params[name] = trial.suggest_int(name, int(low), int(high), log=log)
        else:
            params[name] = trial.suggest_float(name, low, high, log=log)
    return params


def run_search(
    session: Session,
    experiment: m.Experiment,
    base_spec: ExperimentSpec,
    dataset: m.Dataset,
    *,
    sampler_name: str,
    n_trials: int,
    seed: int,
    metric: str,
    warm_start: dict[str, Any] | None = None,
) -> tuple[list[m.ExperimentRun], list[float]]:
    """Run `n_trials` trials. Returns the runs and the best-so-far validation curve."""
    study = optuna.create_study(direction="maximize", sampler=make_sampler(sampler_name, seed))
    space = SEARCH_SPACES[base_spec.model]
    if warm_start:
        seeded = {k: v for k, v in warm_start.items() if k in space}
        if len(seeded) == len(space):
            study.enqueue_trial(seeded)
    runs: list[m.ExperimentRun] = []
    curve: list[float] = []
    best = float("-inf")
    for _ in range(n_trials):
        trial = study.ask()
        params = suggest(trial, base_spec.model)
        spec = base_spec.model_copy(update={"params": {**base_spec.params, **params}})
        try:
            run = execute_run(session, experiment, spec, dataset, trial_number=trial.number, sampler=sampler_name)
        except BudgetExceeded:
            study.tell(trial, state=optuna.trial.TrialState.FAIL)
            break
        runs.append(run)
        if run.status == RunStatus.SUCCEEDED:
            value = float(run.metrics["val"][metric])
            study.tell(trial, value)
            best = max(best, value)
        else:
            study.tell(trial, state=optuna.trial.TrialState.FAIL)
        curve.append(best)
    return runs, curve
