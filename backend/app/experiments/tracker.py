"""Experiment tracking: every sandbox execution is recorded with what is needed to repeat it."""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.benchmarks import faults
from app.config import REPO_ROOT, get_settings
from app.coordination.bus import emit
from app.database import models as m
from app.database.base import utcnow
from app.evaluation.verification import verify_run
from app.execution.base import ExecutionRequest
from app.execution.factory import get_executor
from app.experiments.templates import canonical_config, render_script, sha256_text
from app.schemas.contracts import ExperimentSpec
from app.schemas.enums import RunStatus

log = structlog.get_logger(__name__)


class BudgetExceeded(RuntimeError):
    """The workflow has used its sandbox-run budget."""


def runs_used(session: Session, workflow_id: uuid.UUID) -> int:
    """Sandbox executions charged to a workflow (reused results are free)."""
    return int(
        session.scalar(
            select(func.count())
            .select_from(m.ExperimentRun)
            .where(
                m.ExperimentRun.workflow_id == workflow_id,
                m.ExperimentRun.reused_from_id.is_(None),
            )
        )
        or 0
    )


def run_budget(workflow: m.Workflow) -> int:
    return int(workflow.config.get("limits", {}).get("max_experiment_runs", 60))


def get_or_create_experiment(
    session: Session,
    *,
    workflow_id: uuid.UUID,
    task_id: uuid.UUID | None,
    dataset: m.Dataset,
    spec: ExperimentSpec,
    key: str | None = None,
    kind: str | None = None,
    generation: int = 0,
    hypothesis_id: uuid.UUID | None = None,
) -> m.Experiment:
    key = key or spec.key
    experiment = session.scalar(
        select(m.Experiment).where(m.Experiment.workflow_id == workflow_id, m.Experiment.key == key)
    )
    if experiment is None:
        experiment = m.Experiment(
            workflow_id=workflow_id,
            task_id=task_id,
            dataset_id=dataset.id,
            hypothesis_id=hypothesis_id,
            key=key,
            name=spec.name,
            kind=kind or spec.kind,
            generation=generation,
            spec=spec.model_dump(mode="json"),
        )
        session.add(experiment)
        session.flush()
    return experiment


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _register(session: Session, run: m.ExperimentRun, path: Path, kind: str) -> None:
    session.add(
        m.ExperimentArtifact(
            run_id=run.id,
            name=path.name,
            kind=kind,
            path=str(path),
            size_bytes=path.stat().st_size,
            sha256=_sha256_file(path),
        )
    )


def _sandbox_dependencies() -> list[str]:
    path = REPO_ROOT / "experiment-sandbox" / "requirements.txt"
    if not path.exists():
        return []
    return [ln.strip() for ln in path.read_text().splitlines() if ln.strip() and not ln.startswith("#")]


def execute_run(
    session: Session,
    experiment: m.Experiment,
    spec: ExperimentSpec,
    dataset: m.Dataset,
    *,
    trial_number: int | None = None,
    sampler: str | None = None,
    force: bool = False,
) -> m.ExperimentRun:
    """Run one experiment configuration in the sandbox, or reuse an identical earlier run.

    Identity is sha256(dataset checksum, generated code); the code embeds the full
    configuration and seeds. `force=True` re-executes regardless (reproduction checks).
    """
    workflow = session.get_one(m.Workflow, experiment.workflow_id)
    code = render_script(spec)
    code_sha = sha256_text(code)
    run_hash = hashlib.sha256(f"{dataset.checksum}:{code_sha}".encode()).hexdigest()
    config = canonical_config(spec)

    if not force:
        previous = session.scalar(
            select(m.ExperimentRun)
            .where(
                m.ExperimentRun.workflow_id == workflow.id,
                m.ExperimentRun.run_hash == run_hash,
                m.ExperimentRun.status == RunStatus.SUCCEEDED,
                m.ExperimentRun.reused_from_id.is_(None),
            )
            .order_by(m.ExperimentRun.started_at)
        )
        if previous is not None:
            if previous.experiment_id == experiment.id and trial_number == previous.trial_number:
                return previous
            reused = m.ExperimentRun(
                experiment_id=experiment.id,
                workflow_id=workflow.id,
                run_hash=run_hash,
                seed=spec.seed,
                trial_number=trial_number,
                sampler=sampler,
                config=config,
                status=RunStatus.SUCCEEDED,
                metrics=previous.metrics,
                verified_metrics=previous.verified_metrics,
                environment=previous.environment,
                code_sha256=code_sha,
                executor=previous.executor,
                simulated=previous.simulated,
                reused_from_id=previous.id,
                duration_s=0.0,
                exit_code=0,
                finished_at=utcnow(),
            )
            session.add(reused)
            session.flush()
            for artifact in previous.artifacts:
                session.add(
                    m.ExperimentArtifact(
                        run_id=reused.id,
                        name=artifact.name,
                        kind=artifact.kind,
                        path=artifact.path,
                        size_bytes=artifact.size_bytes,
                        sha256=artifact.sha256,
                    )
                )
            session.flush()
            session.refresh(reused)
            return reused

    used, budget = runs_used(session, workflow.id), run_budget(workflow)
    if used >= budget:
        raise BudgetExceeded(f"sandbox-run budget exhausted ({used}/{budget})")

    executor = get_executor(workflow.config.get("executor"))
    run = m.ExperimentRun(
        experiment_id=experiment.id,
        workflow_id=workflow.id,
        run_hash=run_hash,
        seed=spec.seed,
        trial_number=trial_number,
        sampler=sampler,
        config=config,
        code_sha256=code_sha,
        executor=executor.name,
        simulated=executor.simulated,
    )
    session.add(run)
    session.flush()
    run_dir = get_settings().artifacts_dir / str(workflow.id) / "runs" / str(run.id)
    (run_dir / "code").mkdir(parents=True, exist_ok=True)
    (run_dir / "code" / "experiment.py").write_text(code)
    (run_dir / "spec.json").write_text(json.dumps(spec.model_dump(mode="json"), indent=1))
    emit(
        session,
        workflow.id,
        "experiment.started",
        {"run_id": str(run.id), "experiment": experiment.key, "trial": trial_number, "sampler": sampler},
    )
    # Release the transaction while the container runs so other tasks can write.
    session.commit()

    result = faults.before_execution(session, workflow) or executor.run(
        ExecutionRequest(code=code, dataset_path=Path(dataset.path), output_dir=run_dir / "out", spec=config)
    )
    faults.after_execution(workflow, run_dir / "out")
    (run_dir / "stdout.log").write_text(result.stdout)
    (run_dir / "stderr.log").write_text(result.stderr)
    run.duration_s = result.duration_s
    run.exit_code = result.exit_code
    run.finished_at = utcnow()
    run.simulated = result.simulated
    environment: dict[str, Any] = {
        "executor": result.executor,
        "simulated": result.simulated,
        "policy": result.policy,
        "dataset": {"id": str(dataset.id), "checksum": dataset.checksum, "name": dataset.name},
        "declared_dependencies": _sandbox_dependencies(),
    }
    for name, kind in (("stdout.log", "log"), ("stderr.log", "log"), ("spec.json", "config")):
        _register(session, run, run_dir / name, kind)
    _register(session, run, run_dir / "code" / "experiment.py", "code")
    metrics_path = run_dir / "out" / "metrics.json"
    if result.ok and metrics_path.exists():
        run.metrics = json.loads(metrics_path.read_text())
        env_path = run_dir / "out" / "environment.json"
        if env_path.exists():
            environment["runtime"] = json.loads(env_path.read_text())
            _register(session, run, env_path, "environment")
        _register(session, run, metrics_path, "metrics")
        _register(session, run, run_dir / "out" / "predictions.csv", "predictions")
        session.flush()
        session.refresh(run)
        verified, discrepancy = verify_run(run)
        run.verified_metrics = {**verified, "max_abs_discrepancy": discrepancy}
        run.status = RunStatus.SUCCEEDED
    else:
        run.status = RunStatus.TIMEOUT if result.timed_out else RunStatus.FAILED
        run.error = (result.stderr or "no metrics produced")[-2000:]
        log.warning("experiment.failed", run_id=str(run.id), exit_code=result.exit_code)
    run.environment = environment
    emit(
        session,
        workflow.id,
        "experiment.finished",
        {
            "run_id": str(run.id),
            "experiment": experiment.key,
            "status": run.status,
            "duration_s": round(run.duration_s, 2),
            "test": {k: run.metrics.get("test", {}).get(k) for k in ("pr_auc", "roc_auc", "f1")},
            "simulated": run.simulated,
        },
    )
    session.commit()
    return run


def purge_workspace(workflow_id: uuid.UUID) -> None:
    """Remove a workflow's artifact directory (used by tests)."""
    shutil.rmtree(get_settings().artifacts_dir / str(workflow_id), ignore_errors=True)
