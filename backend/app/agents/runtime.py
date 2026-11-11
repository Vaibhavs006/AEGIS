"""Agent runtime: one code path executes every agent, driven by its definition."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.tools import REGISTRY
from app.benchmarks import faults
from app.database import models as m
from app.providers.base import LLMProvider, LLMRequest
from app.schemas.contracts import CONTRACTS, Contract
from app.schemas.enums import TaskStatus
from app.security.tools import ToolContext

T = TypeVar("T", bound=BaseModel)


class TokenBudgetExceeded(RuntimeError):
    pass


@dataclass
class Usage:
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    tool_calls: int = 0
    sandbox_seconds: float = 0.0
    model: str | None = None
    confidence: float | None = None


@dataclass
class SkillContext:
    session: Session
    workflow: m.Workflow
    task: m.Task
    instance: m.AgentInstance
    provider: LLMProvider
    usage: Usage = field(default_factory=Usage)

    @property
    def definition(self) -> m.AgentDefinition:
        return self.instance.definition

    @property
    def project(self) -> m.Project:
        return self.session.get_one(m.Project, self.workflow.project_id)

    @property
    def budget(self) -> dict[str, Any]:
        return dict(self.workflow.config.get("budget", {}))

    def feature(self, name: str) -> bool:
        return bool(self.workflow.config.get("features", {}).get(name, True))

    def param(self, name: str, default: Any = None) -> Any:
        return self.definition.parameters.get(name, default)

    def llm(self, schema: type[T], *, purpose: str, prompt: str, context: dict[str, Any]) -> T:
        """Structured model call under the workflow's token budget."""
        limit = int(self.workflow.config.get("limits", {}).get("max_tokens", 400_000))
        spent = self.session.scalar(
            select(func.coalesce(func.sum(m.AgentExecution.input_tokens + m.AgentExecution.output_tokens), 0)).where(
                m.AgentExecution.workflow_id == self.workflow.id
            )
        )
        spent = int(spent or 0) + self.usage.input_tokens + self.usage.output_tokens
        if spent >= limit:
            raise TokenBudgetExceeded(f"token budget exhausted ({spent}/{limit})")
        faults.before_llm(self.workflow, schema)
        response = self.provider.generate(
            LLMRequest(
                tier=self.definition.model_tier,
                purpose=purpose,
                system=self.definition.system_prompt,
                prompt=prompt,
                context=context,
            ),
            schema,
        )
        self.usage.llm_calls += 1
        self.usage.input_tokens += response.usage.input_tokens
        self.usage.output_tokens += response.usage.output_tokens
        self.usage.cost_usd += response.usage.cost_usd
        self.usage.model = response.usage.model
        return faults.after_llm(self.workflow, response.output)  # type: ignore[return-value]

    def tool(self, name: str, /, **kwargs: Any) -> Any:
        self.usage.tool_calls += 1
        result = REGISTRY.call(ToolContext(self.session, self.workflow, self.task, self.instance), name, **kwargs)
        if name == "sandbox_run" and result.reused_from_id is None:
            self.usage.sandbox_seconds += result.duration_s
        if name == "hyperparameter_search":
            self.usage.sandbox_seconds += sum(r.duration_s for r in result[0] if r.reused_from_id is None)
        return result

    def tasks(self, category: str) -> list[m.Task]:
        return list(
            self.session.scalars(
                select(m.Task)
                .where(
                    m.Task.workflow_id == self.workflow.id,
                    m.Task.category == category,
                    m.Task.status == TaskStatus.SUCCEEDED,
                )
                .order_by(m.Task.finished_at)
            )
        )

    def result(self, category: str, schema: type[T]) -> T | None:
        """Result of the most recently completed task of a category."""
        done = self.tasks(category)
        return schema.model_validate(done[-1].result) if done else None

    def require(self, category: str, schema: type[T]) -> T:
        value = self.result(category, schema)
        if value is None:
            raise RuntimeError(f"task '{self.task.key}' needs a completed '{category}' task")
        return value


Skill = Callable[[SkillContext], Contract]
SKILLS: dict[str, Skill] = {}


def skill(category: str) -> Callable[[Skill], Skill]:
    def register(fn: Skill) -> Skill:
        SKILLS[category] = fn
        return fn

    return register


def run_skill(ctx: SkillContext) -> Contract:
    """Execute the task's skill and enforce its output contract."""
    import app.agents.skills  # noqa: F401  (registers skills)

    handler = SKILLS.get(ctx.task.category)
    if handler is None:
        raise NotImplementedError(f"no skill registered for category '{ctx.task.category}'")
    if ctx.task.category not in ctx.definition.capabilities:
        raise PermissionError(f"agent '{ctx.instance.name}' lacks capability '{ctx.task.category}'")
    faults.before_skill(ctx.workflow, ctx.instance.name, ctx.task.category)
    output = faults.after_skill(ctx.workflow, handler(ctx))
    expected = CONTRACTS[ctx.task.output_schema]
    if not isinstance(output, expected):
        raise TypeError(f"task '{ctx.task.key}' expected {expected.__name__}, got {type(output).__name__}")
    # Round-trip through validation so the stored result is exactly what the contract allows.
    return expected.model_validate(output.model_dump(mode="json"))
