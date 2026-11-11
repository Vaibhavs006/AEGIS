"""Fault injection for resilience benchmarks and tests.

Hooks are no-ops unless a workflow's configuration contains a `faults` mapping, which only
the benchmark harness and tests set. Supported faults:

  executor_fail_first: N      first N sandbox executions exit non-zero
  executor_timeout_first: N   first N sandbox executions time out
  tamper_metrics: delta       add delta to the reported test pr_auc after execution
  agent_fails: {agent, category}   that agent always fails tasks of that category
                                   ("*" = any agent, "@first" = whichever agent tries first)
  provider_invalid_first: {schema, times}   first calls for a schema raise ProviderError
  fabricate_citation: N       first N research summaries cite a source that was not retrieved
  evaluation_tamper: unsupported_claim | drop_experiment | wrong_selection
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import models as m
from app.execution.base import ExecutionResult
from app.providers.base import ProviderError
from app.schemas import contracts as c

_counters: dict[tuple[str, str], Any] = {}
_lock = threading.Lock()


class InjectedFault(RuntimeError):
    pass


def _faults(workflow: m.Workflow) -> dict[str, Any]:
    return dict(workflow.config.get("faults") or {})


def _take(workflow: m.Workflow, name: str, limit: int) -> bool:
    """True for the first `limit` calls with this (workflow, name)."""
    key = (str(workflow.id), name)
    with _lock:
        used = _counters.get(key, 0)
        if used >= limit:
            return False
        _counters[key] = used + 1
        return True


def before_execution(session: Session, workflow: m.Workflow) -> ExecutionResult | None:
    faults = _faults(workflow)
    if not faults:
        return None
    executed = int(
        session.scalar(
            select(func.count()).select_from(m.ExperimentRun).where(
                m.ExperimentRun.workflow_id == workflow.id, m.ExperimentRun.finished_at.is_not(None),
                m.ExperimentRun.reused_from_id.is_(None),
            )
        ) or 0
    )  # fmt: skip
    if executed < int(faults.get("executor_fail_first", 0)):
        return ExecutionResult(1, "", "injected fault: sandbox failure", 0.01, False, "fault", True)
    if executed < int(faults.get("executor_timeout_first", 0)):
        return ExecutionResult(124, "", "injected fault: timed out", 0.01, True, "fault", True)
    return None


def after_execution(workflow: m.Workflow, output_dir: Path) -> None:
    delta = _faults(workflow).get("tamper_metrics")
    path = output_dir / "metrics.json"
    if delta and path.exists():
        metrics = json.loads(path.read_text())
        metrics["test"]["pr_auc"] = float(metrics["test"]["pr_auc"]) + float(delta)
        path.write_text(json.dumps(metrics))


def before_skill(workflow: m.Workflow, agent: str, category: str) -> None:
    fault = _faults(workflow).get("agent_fails")
    if not fault or fault["category"] != category:
        return
    target = fault["agent"]
    if target == "@first":
        # The first agent to attempt the task is the broken one.
        with _lock:
            target = _counters.setdefault((str(workflow.id), f"first:{category}"), agent)  # type: ignore[arg-type]
    if target in ("*", agent):
        raise InjectedFault(f"injected fault: {agent} cannot complete {category}")


def before_llm(workflow: m.Workflow, schema: type[BaseModel]) -> None:
    fault = _faults(workflow).get("provider_invalid_first")
    if fault and fault["schema"] == schema.__name__ and _take(workflow, "provider_invalid", int(fault["times"])):
        raise ProviderError("injected fault: schema-invalid model output")


def after_llm(workflow: m.Workflow, output: BaseModel) -> BaseModel:
    times = int(_faults(workflow).get("fabricate_citation", 0))
    if times and isinstance(output, c.ResearchSummary) and _take(workflow, "fabricate", times):
        fake = c.EvidenceItem(
            source_ref="smith2099invented", title="An invented study", citation="Smith (2099).",
            claim="Oversampling always improves every classifier on every dataset.",
            kind="retrieved_fact", relevance=0.9, quality=0.9, techniques=["random_oversampling"],
        )  # fmt: skip
        return output.model_copy(update={"evidence": [*output.evidence, fake]})
    return output


def after_skill(workflow: m.Workflow, output: c.Contract) -> c.Contract:
    mode = _faults(workflow).get("evaluation_tamper")
    if not mode or not isinstance(output, c.EvaluationReport):
        return output
    if mode == "unsupported_claim":
        claims = list(output.claims)
        for i, claim in enumerate(claims):
            if not claim.supported:
                claims[i] = claim.model_copy(
                    update={"supported": True, "text": f"{claim.experiment_key} clearly beats the baseline."}
                )
                break
        return output.model_copy(update={"claims": claims})
    if mode == "drop_experiment":
        keep = [x for x in output.comparisons if x.experiment_key in (output.baseline_key, output.selected_key)]
        dropped = {x.experiment_key for x in output.comparisons} - {x.experiment_key for x in keep}
        return output.model_copy(
            update={"comparisons": keep, "claims": [x for x in output.claims if x.experiment_key not in dropped]}
        )
    if mode == "wrong_selection":
        best_test = max(
            output.comparisons, key=lambda x: (x.test_metrics.get(output.primary_metric, 0.0), x.experiment_key)
        )
        worst_val = min(output.comparisons, key=lambda x: (x.val_metric, x.experiment_key))
        pick = best_test if best_test.experiment_key != output.selected_key else worst_val
        return output.model_copy(update={"selected_key": pick.experiment_key, "selection_basis": "highest test score"})
    return output
