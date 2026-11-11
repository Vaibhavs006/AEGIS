"""Benchmark configurations: the four systems under comparison and the ablations."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Configuration:
    name: str
    label: str
    description: str
    routing: str
    single_agent: bool
    dynamic_agents: bool
    memory: bool
    review: bool
    adaptive_allocation: bool
    kind: str = "system"  # system | ablation

    def overrides(self) -> dict[str, Any]:
        return {
            "routing": self.routing,
            "features": {
                "single_agent": self.single_agent,
                "dynamic_agents": self.dynamic_agents,
                "memory": self.memory,
                "review": self.review,
                "adaptive_allocation": self.adaptive_allocation,
            },
        }

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


SYSTEMS = [
    Configuration(
        "single_agent", "A · Single agent",
        "One generalist agent performs every task. No independent review, no memory.",
        routing="static", single_agent=True, dynamic_agents=False, memory=False, review=False,
        adaptive_allocation=False,
    ),
    Configuration(
        "fixed_team", "B · Fixed multi-agent",
        "The eight core agents with a fixed role-to-task mapping, including an adversarial reviewer.",
        routing="static", single_agent=False, dynamic_agents=False, memory=False, review=True,
        adaptive_allocation=False,
    ),
    Configuration(
        "dynamic_team", "C · Dynamic multi-agent",
        "Core team plus specialists created on demand, assigned by heuristic routing.",
        routing="heuristic", single_agent=False, dynamic_agents=True, memory=False, review=True,
        adaptive_allocation=False,
    ),
    Configuration(
        "adaptive_aegis", "D · Adaptive AEGIS",
        "Dynamic agents with LinUCB routing, organisational memory and adaptive budget allocation.",
        routing="linucb", single_agent=False, dynamic_agents=True, memory=True, review=True,
        adaptive_allocation=True,
    ),
]  # fmt: skip

_FULL = SYSTEMS[-1]


def _ablate(name: str, label: str, description: str, **changes: Any) -> Configuration:
    return Configuration(**{**asdict(_FULL), "name": name, "label": label, "description": description,
                            "kind": "ablation", **changes})  # fmt: skip


ABLATIONS = [
    _ablate("no_memory", "D minus memory", "Adaptive AEGIS without persistent memory.", memory=False),
    _ablate("no_review", "D minus review", "Adaptive AEGIS without adversarial review.", review=False),
    _ablate("no_dynamic_agents", "D minus dynamic agents", "Adaptive AEGIS restricted to the core team.",
            dynamic_agents=False),
    _ablate("no_learned_routing", "D minus learned routing", "Adaptive AEGIS with heuristic routing.",
            routing="heuristic"),
    _ablate("no_adaptive_allocation", "D minus adaptive allocation",
            "Adaptive AEGIS with first-come budget allocation.", adaptive_allocation=False),
]  # fmt: skip

ALL = {c.name: c for c in (*SYSTEMS, *ABLATIONS)}

METRICS = [
    {"key": "completion_rate", "label": "Task completion", "higher_is_better": True,
     "description": "Share of benchmark tasks whose workflow reached the expected terminal state."},
    {"key": "correctness", "label": "Output correctness", "higher_is_better": True,
     "description": "Mean grader score against planted ground truth, in [0, 1]."},
    {"key": "evidence_quality", "label": "Evidence quality", "higher_is_better": True,
     "description": "Recall of expected sources on retrieval tasks; fabricated citations score zero."},
    {"key": "reproducibility", "label": "Experiment reproducibility", "higher_is_better": True,
     "description": "Share of re-executed experiments whose metrics match exactly."},
    {"key": "code_execution_success", "label": "Code execution success", "higher_is_better": True,
     "description": "Share of sandbox executions that exit cleanly with verified metrics."},
    {"key": "coordination_overhead", "label": "Coordination overhead", "higher_is_better": False,
     "description": "Inter-agent messages per completed workflow task."},
    {"key": "llm_calls", "label": "LLM calls", "higher_is_better": False,
     "description": "Structured model calls per benchmark task."},
    {"key": "tokens", "label": "Tokens", "higher_is_better": False,
     "description": "Tokens per benchmark task (estimated when the mock provider is used)."},
    {"key": "cost_usd", "label": "Model cost (USD)", "higher_is_better": False,
     "description": "Estimated model spend per benchmark task; zero with the mock provider."},
    {"key": "latency_s", "label": "Latency (s)", "higher_is_better": False,
     "description": "Wall-clock seconds per benchmark task."},
    {"key": "sandbox_runs", "label": "Sandbox runs", "higher_is_better": False,
     "description": "Experiment executions per benchmark task."},
    {"key": "failure_recovery_rate", "label": "Failure recovery", "higher_is_better": True,
     "description": "Share of injected faults after which the workflow still met its goal."},
    {"key": "routing_accuracy", "label": "Routing effectiveness", "higher_is_better": True,
     "description": "Share of delegation tasks routed to an agent whose measured reward is within 0.02 of the best agent's."},
    {"key": "repeat_improvement", "label": "Repeated-task improvement", "higher_is_better": True,
     "description": "Mean score gain from the first to the second attempt at the same task."},
]  # fmt: skip
