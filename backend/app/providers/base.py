"""Provider-independent LLM interface.

Agents never name a model. They state a tier (planning, research, ...) and a schema; the
provider resolves the model from settings and returns a validated instance plus usage.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

# USD per million tokens (input, output). Source: Anthropic price list, cached 2026-11-03.
PRICING: dict[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass(frozen=True)
class LLMRequest:
    tier: str
    purpose: str
    system: str
    prompt: str
    # Structured facts the agent is reasoning over. The mock provider reads only this;
    # real providers receive it rendered into the prompt.
    context: dict[str, Any] = field(default_factory=dict)
    max_tokens: int = 16000


@dataclass(frozen=True)
class LLMUsage:
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float
    estimated: bool  # True when token counts are estimates rather than provider metadata


@dataclass(frozen=True)
class LLMResponse[T]:
    output: T
    usage: LLMUsage


class ProviderError(RuntimeError):
    """The provider could not produce a schema-valid response."""


class LLMProvider(ABC):
    name: str

    @abstractmethod
    def generate(self, request: LLMRequest, schema: type[T]) -> LLMResponse[T]:
        """Return an instance of `schema`. Raise ProviderError on failure."""


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICING.get(model, (0.0, 0.0))
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def estimate_tokens(text: str) -> int:
    """Rough token estimate (about four characters per token). Flagged as estimated."""
    return max(1, len(text) // 4)


class Stopwatch:
    def __enter__(self) -> Stopwatch:
        self.start = time.perf_counter()
        return self

    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self.start) * 1000

    def __exit__(self, *_: object) -> None:
        self.ms = self.elapsed_ms()
