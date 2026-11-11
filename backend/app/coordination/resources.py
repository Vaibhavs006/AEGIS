"""Budget allocation as a small integer program.

Each consumer of sandbox runs (candidate experiments, hyperparameter trials, replication
splits, the reviewer's reproduction run) asks for units of work. Every additional unit of
a consumer is worth less than the previous one (geometric decay), which encodes the
expected value of additional work. We maximise total value subject to the remaining
budget, with mandatory minimums.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp


@dataclass(frozen=True)
class Demand:
    name: str
    min_units: int
    max_units: int
    unit_cost: float  # sandbox runs consumed per unit
    unit_value: float  # value of the first unit beyond the minimum
    decay: float = 0.85  # each further unit is worth `decay` times the previous one


def allocate(budget: float, demands: list[Demand]) -> dict[str, int]:
    """Return units per demand. Minimums are honoured first, in the given order."""
    allocation: dict[str, int] = {}
    remaining = budget
    for demand in demands:
        affordable = int(remaining // demand.unit_cost) if demand.unit_cost > 0 else demand.min_units
        granted = max(0, min(demand.min_units, affordable))
        allocation[demand.name] = granted
        remaining -= granted * demand.unit_cost
    values: list[float] = []
    costs: list[float] = []
    owners: list[str] = []
    for demand in demands:
        if allocation[demand.name] < demand.min_units:
            continue  # the minimum itself was unaffordable; no extras
        for extra in range(demand.max_units - demand.min_units):
            values.append(demand.unit_value * demand.decay**extra)
            costs.append(demand.unit_cost)
            owners.append(demand.name)
    if not values or remaining <= 0:
        return allocation
    result = milp(
        c=-np.asarray(values),
        constraints=LinearConstraint(np.asarray([costs]), ub=[remaining]),
        integrality=np.ones(len(values)),
        bounds=Bounds(0, 1),
    )
    if not result.success:
        raise RuntimeError(f"budget allocation failed: {result.message}")
    for owner, chosen in zip(owners, np.round(result.x).astype(int), strict=True):
        allocation[owner] += int(chosen)
    return allocation


def uniform_allocate(budget: float, demands: list[Demand]) -> dict[str, int]:
    """Non-adaptive baseline: grant each demand its maximum in order until the budget ends."""
    allocation: dict[str, int] = {}
    remaining = budget
    for demand in demands:
        affordable = int(remaining // demand.unit_cost) if demand.unit_cost > 0 else demand.max_units
        granted = max(0, min(demand.max_units, affordable))
        allocation[demand.name] = granted
        remaining -= granted * demand.unit_cost
    return allocation
