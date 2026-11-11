"""Disjoint LinUCB contextual bandit (Li et al., 2010).

Each arm a keeps A_a = I*lambda + sum(x x^T) and b_a = sum(r x). The score of arm a for
context x is theta_a^T x + alpha * sqrt(x^T A_a^-1 x) with theta_a = A_a^-1 b_a.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class LinUCB:
    dim: int
    alpha: float = 0.6
    ridge: float = 1.0
    A: dict[str, np.ndarray] = field(default_factory=dict)
    b: dict[str, np.ndarray] = field(default_factory=dict)
    pulls: dict[str, int] = field(default_factory=dict)

    def _ensure(self, arm: str) -> None:
        if arm not in self.A:
            self.A[arm] = np.eye(self.dim) * self.ridge
            self.b[arm] = np.zeros(self.dim)
            self.pulls[arm] = 0

    def scores(self, arms: list[str], x: np.ndarray) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for arm in arms:
            self._ensure(arm)
            inverse = np.linalg.inv(self.A[arm])
            theta = inverse @ self.b[arm]
            mean = float(theta @ x)
            bonus = float(self.alpha * np.sqrt(max(x @ inverse @ x, 0.0)))
            out[arm] = {"mean": mean, "bonus": bonus, "ucb": mean + bonus}
        return out

    def select(self, arms: list[str], x: np.ndarray) -> tuple[str, dict[str, dict[str, float]]]:
        scores = self.scores(arms, x)
        # Ties are broken by arm name so selection is reproducible.
        best = min(arms, key=lambda arm: (-round(scores[arm]["ucb"], 12), arm))
        return best, scores

    def update(self, arm: str, x: np.ndarray, reward: float) -> None:
        self._ensure(arm)
        self.A[arm] += np.outer(x, x)
        self.b[arm] += reward * x
        self.pulls[arm] += 1

    def to_state(self) -> dict[str, Any]:
        return {
            "dim": self.dim,
            "alpha": self.alpha,
            "ridge": self.ridge,
            "arms": {
                arm: {"A": self.A[arm].tolist(), "b": self.b[arm].tolist(), "pulls": self.pulls[arm]}
                for arm in sorted(self.A)
            },
        }

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> LinUCB:
        bandit = cls(dim=state["dim"], alpha=state["alpha"], ridge=state["ridge"])
        for arm, data in state.get("arms", {}).items():
            bandit.A[arm] = np.asarray(data["A"], dtype=float)
            bandit.b[arm] = np.asarray(data["b"], dtype=float)
            bandit.pulls[arm] = int(data["pulls"])
        return bandit
