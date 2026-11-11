"""Request and response models of the REST API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class ErrorResponse(BaseModel):
    error: str
    detail: Any = None


class ProjectCreate(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    objective: str = Field(min_length=20, max_length=5000)
    constraints: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, int] = Field(default_factory=dict)
    dataset_id: uuid.UUID | None = None
    dataset_preset: (
        Literal["synthetic_imbalanced", "synthetic_imbalanced_leaky", "synthetic_imbalanced_nonlinear_leak"] | None
    ) = None


class ProjectOut(ApiModel):
    id: uuid.UUID
    name: str
    objective: str
    constraints: dict[str, Any]
    budget: dict[str, Any]
    dataset_id: uuid.UUID | None
    is_demo: bool
    created_at: datetime
    run_count: int = 0
    latest_run: RunOut | None = None


class RunFeatures(BaseModel):
    single_agent: bool = False
    dynamic_agents: bool = True
    memory: bool = True
    review: bool = True
    adaptive_allocation: bool = True


class RunCreate(BaseModel):
    routing: Literal["static", "heuristic", "linucb"] = "linucb"
    features: RunFeatures = Field(default_factory=RunFeatures)
    budget: dict[str, int] = Field(default_factory=dict)
    limits: dict[str, int] = Field(default_factory=dict)
    executor: Literal["docker", "mock"] | None = None
    provider: Literal["mock", "anthropic"] | None = None


class RunOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    status: str
    control: str
    phase: str
    config: dict[str, Any]
    charter: dict[str, Any]
    summary: dict[str, Any]
    usage: dict[str, Any]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    project_name: str | None = None
    task_counts: dict[str, int] = Field(default_factory=dict)


class TaskOut(ApiModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    key: str
    title: str
    description: str
    category: str
    status: str
    priority: int
    complexity: float
    input_schema: str
    output_schema: str
    input: dict[str, Any]
    acceptance_criteria: list[str]
    result: dict[str, Any] | None
    evaluation: dict[str, Any] | None
    routing: dict[str, Any]
    retry_count: int
    max_retries: int
    timeout_s: int
    created_by: str
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    assigned_agent: str | None = None
    depends_on: list[str] = Field(default_factory=list)


class TaskGraphOut(BaseModel):
    tasks: list[TaskOut]
    edges: list[dict[str, str]]
    checkpoints: int


class AgentOut(BaseModel):
    id: uuid.UUID
    name: str
    role: str
    objective: str
    status: str
    depth: int
    parent_id: uuid.UUID | None
    is_dynamic: bool
    spawn_reason: str | None
    capabilities: list[str]
    allowed_tools: list[str]
    model_tier: str
    parameters: dict[str, Any]
    budget: dict[str, Any]
    evaluation_criterion: str
    current_task: str | None
    tasks: list[dict[str, Any]]
    stats: dict[str, Any]
    created_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    type: str
    sender: str
    recipient: str
    task: str | None
    payload: dict[str, Any]
    created_at: datetime


class AgentsOut(BaseModel):
    agents: list[AgentOut]
    messages: list[MessageOut]
    limits: dict[str, Any]


class ArtifactOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    media_type: str
    size_bytes: int
    sha256: str
    meta: dict[str, Any]
    created_at: datetime
    source: Literal["generated", "experiment"]
    run_id: uuid.UUID | None = None
    experiment_key: str | None = None
    download_url: str


class ApprovalDecision(BaseModel):
    approve: bool
    decided_by: str = Field("operator", max_length=120)


class BenchmarkStart(BaseModel):
    seeds: list[int] = Field(default_factory=lambda: [0, 1, 2], min_length=1, max_length=10)
    configurations: list[str] | None = None
    categories: list[str] | None = None


ProjectOut.model_rebuild()
