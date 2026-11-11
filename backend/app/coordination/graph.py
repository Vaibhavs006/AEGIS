"""Task dependency graph: validation and readiness."""

from __future__ import annotations

from collections import deque

from app.schemas.contracts import CONTRACTS, TaskSpec
from app.schemas.enums import TaskCategory, TaskStatus

# A failed task in one of these categories does not stop the workflow; its dependants run
# without it and the report states what is missing.
OPTIONAL_CATEGORIES = {TaskCategory.OPTIMIZATION, TaskCategory.MEMORY_CURATION}


class GraphError(ValueError):
    """The task graph is not a valid DAG."""


def validate_specs(specs: list[TaskSpec], *, max_tasks: int, existing: set[str] | None = None) -> list[str]:
    """Validate a plan. Returns task keys in a topological order or raises GraphError."""
    existing = existing or set()
    keys = [s.key for s in specs]
    if len(specs) > max_tasks:
        raise GraphError(f"plan has {len(specs)} tasks; the limit is {max_tasks}")
    duplicates = {k for k in keys if keys.count(k) > 1} | (set(keys) & existing)
    if duplicates:
        raise GraphError(f"duplicate task keys: {sorted(duplicates)}")
    known = set(keys) | existing
    for spec in specs:
        missing = [d for d in spec.depends_on if d not in known]
        if missing:
            raise GraphError(f"task '{spec.key}' depends on unknown tasks {missing}")
        if spec.key in spec.depends_on:
            raise GraphError(f"task '{spec.key}' depends on itself")
        if spec.output_schema not in CONTRACTS:
            raise GraphError(f"task '{spec.key}' has unknown output schema '{spec.output_schema}'")
    return topological_order({s.key: [d for d in s.depends_on if d in set(keys)] for s in specs})


def topological_order(dependencies: dict[str, list[str]]) -> list[str]:
    """Kahn's algorithm. Raises GraphError naming the tasks on a cycle."""
    indegree = {key: len(deps) for key, deps in dependencies.items()}
    dependants: dict[str, list[str]] = {key: [] for key in dependencies}
    for key, deps in dependencies.items():
        for dep in deps:
            dependants[dep].append(key)
    queue = deque(sorted(k for k, n in indegree.items() if n == 0))
    order: list[str] = []
    while queue:
        key = queue.popleft()
        order.append(key)
        for child in sorted(dependants[key]):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if len(order) != len(dependencies):
        raise GraphError(f"dependency cycle among {sorted(set(dependencies) - set(order))}")
    return order


def is_optional(category: str, task_input: dict[str, object] | None = None) -> bool:
    return category in OPTIONAL_CATEGORIES or bool((task_input or {}).get("optional"))


def dependency_satisfied(status: str, optional: bool) -> bool:
    return status == TaskStatus.SUCCEEDED or (status == TaskStatus.FAILED and optional)


def dependency_dead(status: str, optional: bool) -> bool:
    """True when a dependency can never be satisfied."""
    return status == TaskStatus.CANCELLED or (status == TaskStatus.FAILED and not optional)
