from __future__ import annotations

from app.config import get_settings
from app.execution.base import Executor

_override: Executor | None = None


def set_executor(executor: Executor | None) -> None:
    """Install a specific executor (tests and the benchmark harness)."""
    global _override
    _override = executor


def get_executor(name: str | None = None) -> Executor:
    if _override is not None:
        return _override
    name = name or get_settings().executor
    if name == "docker":
        from app.execution.docker_sandbox import DockerSandbox

        return DockerSandbox()
    if name == "mock":
        from app.execution.mock_executor import MockExecutor

        return MockExecutor()
    raise ValueError(f"unknown executor: {name}")
