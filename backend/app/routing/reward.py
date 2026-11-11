"""Reward function for routing decisions.

reward = clip(W_SUCCESS*success + W_QUALITY*quality
              - W_LATENCY*min(latency/latency_ref, 1) - W_COST*min(cost/cost_ref, 1), 0, 1)

`success` and `quality` come from deterministic task evaluation and reviewer outcomes,
never from an agent's self-reported confidence. Cost is expressed in "work units":
sandbox seconds plus estimated LLM cost converted at WORK_UNITS_PER_USD.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

W_SUCCESS = 0.3
W_QUALITY = 0.5
W_LATENCY = 0.1
W_COST = 0.1
WORK_UNITS_PER_USD = 600.0  # one US dollar of model spend weighs as ten sandbox minutes
DEFAULT_LATENCY_REF_S = 120.0
DEFAULT_COST_REF = 60.0


@dataclass(frozen=True)
class Outcome:
    success: bool
    quality: float  # in [0, 1], from verified evaluation
    latency_s: float
    sandbox_seconds: float
    cost_usd: float

    @property
    def work_units(self) -> float:
        return self.sandbox_seconds + self.cost_usd * WORK_UNITS_PER_USD


def compute_reward(
    outcome: Outcome,
    latency_ref_s: float = DEFAULT_LATENCY_REF_S,
    cost_ref: float = DEFAULT_COST_REF,
) -> tuple[float, dict[str, float]]:
    quality = min(max(outcome.quality, 0.0), 1.0) if outcome.success else 0.0
    latency_term = min(outcome.latency_s / latency_ref_s, 1.0)
    cost_term = min(outcome.work_units / cost_ref, 1.0)
    raw = W_SUCCESS * float(outcome.success) + W_QUALITY * quality - W_LATENCY * latency_term - W_COST * cost_term
    reward = min(max(raw, 0.0), 1.0)
    components = {
        **asdict(outcome),
        "quality_used": quality,
        "latency_term": latency_term,
        "cost_term": cost_term,
        "work_units": outcome.work_units,
        "reward": reward,
    }
    return reward, components
