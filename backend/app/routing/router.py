"""Task routing: static, heuristic and learned (LinUCB) strategies behind one interface."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import models as m
from app.routing.linucb import LinUCB
from app.routing.reward import Outcome, compute_reward
from app.schemas.enums import AgentStatus, TaskCategory

CATEGORIES = [c.value for c in TaskCategory]
FEATURE_NAMES = [*(f"cat:{c}" for c in CATEGORIES), "complexity", "priority", "budget_left", "bias"]
FEATURE_DIM = len(FEATURE_NAMES)
POLICY_NAME = "linucb-agent-router"
# The learned policy is used for a task category only after this many verified outcomes
# exist for it; before that the heuristic router decides (cold start).
MIN_CATEGORY_FEEDBACK = 4
HEURISTIC_PRIOR_SUCCESSES = 1.0
HEURISTIC_PRIOR_TRIALS = 2.0
SPECIALIST_COMPLEXITY_THRESHOLD = 0.55


@dataclass(frozen=True)
class RoutingDecision:
    instance: m.AgentInstance
    strategy: str
    detail: dict[str, Any]


def task_features(category: str, complexity: float, priority: int, budget_left: float) -> np.ndarray:
    onehot = [1.0 if category == c else 0.0 for c in CATEGORIES]
    return np.asarray([*onehot, complexity, priority / 10.0, budget_left, 1.0], dtype=float)


def eligible_instances(
    session: Session, workflow_id: uuid.UUID, category: str, exclude: set[uuid.UUID] | None = None
) -> list[m.AgentInstance]:
    instances = session.scalars(
        select(m.AgentInstance)
        .where(
            m.AgentInstance.workflow_id == workflow_id,
            m.AgentInstance.status != AgentStatus.RETIRED,
        )
        .order_by(m.AgentInstance.created_at, m.AgentInstance.name)
    ).all()
    capable = [i for i in instances if category in i.definition.capabilities]
    preferred = [i for i in capable if not exclude or i.id not in exclude]
    # If every capable agent has already failed this task, allow a repeat attempt.
    return preferred or capable


def _history(session: Session, agent_names: list[str], category: str) -> dict[str, dict[str, float]]:
    rows = session.execute(
        select(
            m.RoutingFeedback.agent_name,
            func.count(),
            func.avg(m.RoutingFeedback.reward),
        )
        .where(
            m.RoutingFeedback.agent_name.in_(agent_names),
            m.RoutingFeedback.task_category == category,
        )
        .group_by(m.RoutingFeedback.agent_name)
    ).all()
    return {name: {"n": float(n), "mean_reward": float(avg)} for name, n, avg in rows}


def load_policy(session: Session) -> tuple[m.RoutingPolicy | None, LinUCB]:
    policy = session.scalar(
        select(m.RoutingPolicy)
        .where(m.RoutingPolicy.name == POLICY_NAME, m.RoutingPolicy.is_active.is_(True))
        .order_by(m.RoutingPolicy.version.desc())
    )
    if policy is None:
        return None, LinUCB(dim=FEATURE_DIM)
    return policy, LinUCB.from_state(policy.state)


def select_agent(
    session: Session,
    workflow: m.Workflow,
    task: m.Task,
    *,
    strategy: str,
    budget_left: float,
    exclude: set[uuid.UUID] | None = None,
) -> RoutingDecision:
    """Pick an agent instance for a task. `strategy` is static, heuristic or linucb."""
    candidates = eligible_instances(session, workflow.id, task.category, exclude)
    if not candidates:
        raise LookupError(f"no agent in this workflow can perform '{task.category}' tasks")
    names = [c.definition.name for c in candidates]
    by_name = dict(zip(names, candidates, strict=True))
    features = task_features(task.category, task.complexity, task.priority, budget_left)
    base = {"candidates": names, "features": features.tolist()}

    forced = workflow.config.get("forced_agents", {}).get(task.category)
    if forced in by_name:
        return RoutingDecision(by_name[forced], "forced", {**base, "reason": "forced by run configuration"})
    if strategy == "explore" and len(candidates) > 1:
        # Round-robin over arms, used to gather routing training data.
        seen = session.scalar(
            select(func.count()).select_from(m.RoutingFeedback).where(m.RoutingFeedback.task_category == task.category)
        )
        arm = sorted(names)[int(seen or 0) % len(names)]
        return RoutingDecision(by_name[arm], "explore", {**base, "reason": "forced exploration"})
    if len(candidates) == 1 or strategy == "static":
        # Static routing: the first capable core agent, in registration order.
        chosen = next((c for c in candidates if not c.definition.is_dynamic), candidates[0])
        return RoutingDecision(chosen, "static", {**base, "reason": "single or fixed assignment"})

    history = _history(session, names, task.category)
    if strategy == "linucb":
        policy, bandit = load_policy(session)
        observed = sum(int(h["n"]) for h in history.values())
        if policy is not None and observed >= MIN_CATEGORY_FEEDBACK:
            arm, scores = bandit.select(sorted(names), features)
            return RoutingDecision(
                by_name[arm],
                "linucb",
                {**base, "scores": scores, "policy_version": policy.version, "observed": observed},
            )
        base["cold_start"] = f"{observed} verified outcomes for this category (need {MIN_CATEGORY_FEEDBACK})"

    # Heuristic: smoothed historical reward, with specialists preferred for complex tasks.
    scores_h: dict[str, float] = {}
    for name in names:
        stats = history.get(name, {"n": 0.0, "mean_reward": 0.0})
        smoothed = (stats["mean_reward"] * stats["n"] + HEURISTIC_PRIOR_SUCCESSES) / (
            stats["n"] + HEURISTIC_PRIOR_TRIALS
        )
        specialist = by_name[name].definition.is_dynamic
        fit = 0.15 if specialist == (task.complexity >= SPECIALIST_COMPLEXITY_THRESHOLD) else 0.0
        scores_h[name] = smoothed + fit
    best = min(names, key=lambda n: (-round(scores_h[n], 12), n))
    return RoutingDecision(by_name[best], "heuristic", {**base, "scores": scores_h})


def record_feedback(
    session: Session,
    *,
    workflow_id: uuid.UUID | None,
    task_id: uuid.UUID | None,
    agent_name: str,
    category: str,
    features: list[float],
    strategy: str,
    outcome: Outcome,
    latency_ref_s: float,
    cost_ref: float,
) -> m.RoutingFeedback:
    reward, components = compute_reward(outcome, latency_ref_s, cost_ref)
    policy, _ = load_policy(session)
    feedback = m.RoutingFeedback(
        policy_id=policy.id if policy else None,
        workflow_id=workflow_id,
        task_id=task_id,
        agent_name=agent_name,
        task_category=category,
        features=features,
        strategy=strategy,
        reward=reward,
        components=components,
    )
    session.add(feedback)
    return feedback


def update_policy(session: Session, feedback: list[m.RoutingFeedback]) -> m.RoutingPolicy:
    """Fold verified feedback into the bandit and store the result as a new policy version."""
    previous, bandit = load_policy(session)
    for item in feedback:
        bandit.update(item.agent_name, np.asarray(item.features, dtype=float), item.reward)
    if previous is not None:
        previous.is_active = False
    policy = m.RoutingPolicy(
        name=POLICY_NAME,
        version=(previous.version + 1) if previous else 1,
        algorithm="linucb-disjoint",
        params={"alpha": bandit.alpha, "ridge": bandit.ridge, "features": FEATURE_NAMES},
        state=bandit.to_state(),
        n_updates=(previous.n_updates if previous else 0) + len(feedback),
        is_active=True,
    )
    session.add(policy)
    session.flush()
    for item in feedback:
        item.policy_id = policy.id
    return policy
