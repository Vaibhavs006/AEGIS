"""Execution adapters. Generated code only ever runs through one of these."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ExecutionRequest:
    code: str
    dataset_path: Path
    output_dir: Path
    spec: dict[str, Any] = field(default_factory=dict)
    timeout_s: int | None = None


@dataclass(frozen=True)
class ExecutionResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool
    executor: str
    simulated: bool
    policy: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


class SandboxUnavailable(RuntimeError):
    """The configured sandbox cannot run. Callers must not fall back to host execution."""


class Executor(ABC):
    name: str
    simulated: bool

    @abstractmethod
    def available(self) -> tuple[bool, str]:
        """Whether the executor can run, with a reason when it cannot."""

    @abstractmethod
    def run(self, request: ExecutionRequest) -> ExecutionResult: ...
