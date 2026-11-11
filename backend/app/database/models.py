"""Relational schema. Large outputs live on disk; tables hold metadata and references."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import get_settings
from app.database.base import Base, Embedding, UTCDateTime, enum_check, new_id, utcnow
from app.schemas import enums as e

EMBEDDING_DIM = get_settings().embedding_dim


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=new_id)


def fk(target: str, *, nullable: bool = False, index: bool = True) -> Mapped[Any]:
    return mapped_column(Uuid, ForeignKey(target, ondelete="CASCADE"), nullable=nullable, index=index)


def created() -> Mapped[datetime]:
    return mapped_column(UTCDateTime, default=utcnow, index=True)


def ts() -> Mapped[datetime | None]:
    return mapped_column(UTCDateTime, nullable=True)


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # synthetic | uploaded
    path: Mapped[str] = mapped_column(Text)
    checksum: Mapped[str] = mapped_column(String(64), index=True)
    target: Mapped[str] = mapped_column(String(200))
    n_rows: Mapped[int] = mapped_column(Integer)
    n_features: Mapped[int] = mapped_column(Integer)
    profile: Mapped[dict[str, Any]] = mapped_column(default=dict)
    generator: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()
    __table_args__ = (enum_check("kind", e.DatasetKind),)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    objective: Mapped[str] = mapped_column(Text)
    constraints: Mapped[dict[str, Any]] = mapped_column(default=dict)
    budget: Mapped[dict[str, Any]] = mapped_column(default=dict)
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    workflows: Mapped[list[Workflow]] = relationship(back_populates="project")
    dataset: Mapped[Dataset | None] = relationship()


class Workflow(Base):
    __tablename__ = "workflows"
    id: Mapped[uuid.UUID] = pk()
    project_id: Mapped[uuid.UUID] = fk("projects.id")
    status: Mapped[str] = mapped_column(String(20), default=e.WorkflowStatus.PENDING, index=True)
    control: Mapped[str] = mapped_column(String(20), default=e.WorkflowControl.NONE)
    phase: Mapped[str] = mapped_column(String(40), default="created")
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    charter: Mapped[dict[str, Any]] = mapped_column(default=dict)
    summary: Mapped[dict[str, Any]] = mapped_column(default=dict)
    usage: Mapped[dict[str, Any]] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created()
    started_at: Mapped[datetime | None] = ts()
    finished_at: Mapped[datetime | None] = ts()
    project: Mapped[Project] = relationship(back_populates="workflows")
    tasks: Mapped[list[Task]] = relationship(back_populates="workflow")
    __table_args__ = (
        enum_check("status", e.WorkflowStatus),
        enum_check("control", e.WorkflowControl),
    )


class WorkflowState(Base):
    """Checkpoint written after every orchestration step."""

    __tablename__ = "workflow_states"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    seq: Mapped[int] = mapped_column(Integer)
    phase: Mapped[str] = mapped_column(String(40))
    state: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("workflow_id", "seq"),)


class WorkflowEvent(Base):
    """Append-only event log; the SSE endpoint tails this table."""

    __tablename__ = "workflow_events"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    seq: Mapped[int] = mapped_column(BigInteger)
    type: Mapped[str] = mapped_column(String(60), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("workflow_id", "seq"),)


task_dependencies = Table(
    "task_dependencies",
    Base.metadata,
    Column("task_id", Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    Column("depends_on_id", Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
)


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    key: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(20), default=e.TaskStatus.QUEUED, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=5)
    complexity: Mapped[float] = mapped_column(Float, default=0.5)
    input_schema: Mapped[str] = mapped_column(String(80), default="TaskInput")
    output_schema: Mapped[str] = mapped_column(String(80))
    input: Mapped[dict[str, Any]] = mapped_column(default=dict)
    acceptance_criteria: Mapped[list[str]] = mapped_column(default=list)
    result: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    evaluation: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    assigned_agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="SET NULL"), nullable=True
    )
    routing: Mapped[dict[str, Any]] = mapped_column(default=dict)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=2)
    timeout_s: Mapped[int] = mapped_column(Integer, default=600)
    idempotency_key: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(80), default="planner")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created()
    started_at: Mapped[datetime | None] = ts()
    finished_at: Mapped[datetime | None] = ts()
    workflow: Mapped[Workflow] = relationship(back_populates="tasks")
    dependencies: Mapped[list[Task]] = relationship(
        secondary=task_dependencies,
        primaryjoin=id == task_dependencies.c.task_id,
        secondaryjoin=id == task_dependencies.c.depends_on_id,
    )
    __table_args__ = (
        UniqueConstraint("workflow_id", "key"),
        enum_check("status", e.TaskStatus),
        enum_check("category", e.TaskCategory),
    )


class AgentDefinition(Base):
    """Data-driven agent specification. New specialists are rows, not classes."""

    __tablename__ = "agent_definitions"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer, default=1)
    role: Mapped[str] = mapped_column(String(120))
    objective: Mapped[str] = mapped_column(Text)
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    capabilities: Mapped[list[str]] = mapped_column(default=list)
    allowed_tools: Mapped[list[str]] = mapped_column(default=list)
    grantable_tools: Mapped[list[str]] = mapped_column(default=list)
    model_tier: Mapped[str] = mapped_column(String(40), default="specialist")
    parameters: Mapped[dict[str, Any]] = mapped_column(default=dict)
    input_schema: Mapped[str] = mapped_column(String(80), default="TaskInput")
    output_schema: Mapped[str] = mapped_column(String(80), default="*")
    budget: Mapped[dict[str, Any]] = mapped_column(default=dict)
    evaluation_criterion: Mapped[str] = mapped_column(Text, default="")
    is_dynamic: Mapped[bool] = mapped_column(Boolean, default=False)
    can_spawn: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("name", "version"),)


class AgentInstance(Base):
    __tablename__ = "agent_instances"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    definition_id: Mapped[uuid.UUID] = fk("agent_definitions.id")
    name: Mapped[str] = mapped_column(String(120))
    parent_instance_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="SET NULL"), nullable=True
    )
    depth: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default=e.AgentStatus.IDLE)
    spawn_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    budget_used: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()
    definition: Mapped[AgentDefinition] = relationship()
    __table_args__ = (enum_check("status", e.AgentStatus),)


class AgentExecution(Base):
    __tablename__ = "agent_executions"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    task_id: Mapped[uuid.UUID] = fk("tasks.id")
    agent_instance_id: Mapped[uuid.UUID] = fk("agent_instances.id")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default=e.ExecutionStatus.RUNNING)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    sandbox_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    output_valid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = ts()
    __table_args__ = (enum_check("status", e.ExecutionStatus),)


class AgentMessage(Base):
    __tablename__ = "agent_messages"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    type: Mapped[str] = mapped_column(String(40), index=True)
    sender_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="SET NULL"), nullable=True
    )
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_instances.id", ondelete="SET NULL"), nullable=True
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()
    __table_args__ = (enum_check("type", e.MessageType),)


class MemoryItem(Base):
    __tablename__ = "memory_items"
    id: Mapped[uuid.UUID] = pk()
    kind: Mapped[str] = mapped_column(String(20), index=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("workflows.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    tags: Mapped[list[str]] = mapped_column(default=list)
    embedding: Mapped[list[float] | None] = mapped_column(Embedding(EMBEDDING_DIM), nullable=True)
    embedder: Mapped[str] = mapped_column(String(120), default="hashing")
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("memory_items.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(200), default="workflow")
    source_quality: Mapped[float] = mapped_column(Float, default=0.5)
    status: Mapped[str] = mapped_column(String(20), default=e.MemoryStatus.ACTIVE, index=True)
    access_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = ts()
    created_at: Mapped[datetime] = created()
    __table_args__ = (enum_check("kind", e.MemoryKind), enum_check("status", e.MemoryStatus))


class EvidenceSource(Base):
    __tablename__ = "evidence_sources"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    provider: Mapped[str] = mapped_column(String(60))
    source_ref: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(400))
    citation: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    snippet: Mapped[str] = mapped_column(Text, default="")
    quality: Mapped[float] = mapped_column(Float, default=0.5)
    relevance: Mapped[float] = mapped_column(Float, default=0.0)
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    retrieved_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("workflow_id", "provider", "source_ref"),)


class Hypothesis(Base):
    __tablename__ = "hypotheses"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    key: Mapped[str] = mapped_column(String(40))
    statement: Mapped[str] = mapped_column(Text)
    independent_variable: Mapped[str] = mapped_column(Text, default="")
    dependent_variable: Mapped[str] = mapped_column(Text, default="")
    comparison: Mapped[str] = mapped_column(Text, default="")
    expected_outcome: Mapped[str] = mapped_column(Text, default="")
    confounders: Mapped[list[str]] = mapped_column(default=list)
    validation_strategy: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default=e.HypothesisStatus.PROPOSED)
    verdict: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()
    evidence_links: Mapped[list[HypothesisEvidence]] = relationship(back_populates="hypothesis")
    __table_args__ = (UniqueConstraint("workflow_id", "key"), enum_check("status", e.HypothesisStatus))


class HypothesisEvidence(Base):
    __tablename__ = "hypothesis_evidence"
    hypothesis_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("hypotheses.id", ondelete="CASCADE"), primary_key=True
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("evidence_sources.id", ondelete="CASCADE"), primary_key=True
    )
    stance: Mapped[str] = mapped_column(String(20), default=e.EvidenceStance.CONTEXT)
    note: Mapped[str] = mapped_column(Text, default="")
    hypothesis: Mapped[Hypothesis] = relationship(back_populates="evidence_links")
    evidence: Mapped[EvidenceSource] = relationship()
    __table_args__ = (enum_check("stance", e.EvidenceStance),)


class Experiment(Base):
    __tablename__ = "experiments"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("hypotheses.id", ondelete="SET NULL"), nullable=True
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("datasets.id"))
    key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20))
    # Experiments are regenerated when a review invalidates them (e.g. a leaking feature).
    generation: Mapped[int] = mapped_column(Integer, default=0)
    spec: Mapped[dict[str, Any]] = mapped_column(default=dict)
    search: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()
    runs: Mapped[list[ExperimentRun]] = relationship(back_populates="experiment")
    __table_args__ = (UniqueConstraint("workflow_id", "key"), enum_check("kind", e.ExperimentKind))


class ExperimentRun(Base):
    __tablename__ = "experiment_runs"
    id: Mapped[uuid.UUID] = pk()
    experiment_id: Mapped[uuid.UUID] = fk("experiments.id")
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    # sha256(dataset checksum + code + config + seed); identical runs are never repeated.
    run_hash: Mapped[str] = mapped_column(String(64), index=True)
    seed: Mapped[int] = mapped_column(Integer)
    trial_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sampler: Mapped[str | None] = mapped_column(String(40), nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(20), default=e.RunStatus.RUNNING)
    metrics: Mapped[dict[str, Any]] = mapped_column(default=dict)
    verified_metrics: Mapped[dict[str, Any]] = mapped_column(default=dict)
    environment: Mapped[dict[str, Any]] = mapped_column(default=dict)
    code_sha256: Mapped[str] = mapped_column(String(64), default="")
    executor: Mapped[str] = mapped_column(String(20), default="docker")
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    reused_from_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = ts()
    experiment: Mapped[Experiment] = relationship(back_populates="runs")
    artifacts: Mapped[list[ExperimentArtifact]] = relationship(back_populates="run")
    __table_args__ = (
        Index("ix_runs_workflow_hash", "workflow_id", "run_hash"),
        enum_check("status", e.RunStatus),
    )


class ExperimentArtifact(Base):
    __tablename__ = "experiment_artifacts"
    id: Mapped[uuid.UUID] = pk()
    run_id: Mapped[uuid.UUID] = fk("experiment_runs.id")
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(40))
    path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = created()
    run: Mapped[ExperimentRun] = relationship(back_populates="artifacts")


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    experiment_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("experiment_runs.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(60), index=True)
    evaluator: Mapped[str] = mapped_column(String(120))
    passed: Mapped[bool] = mapped_column(Boolean)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()


class RoutingPolicy(Base):
    __tablename__ = "routing_policies"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(Integer)
    algorithm: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    state: Mapped[dict[str, Any]] = mapped_column(default=dict)
    n_updates: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("name", "version"),)


class RoutingFeedback(Base):
    __tablename__ = "routing_feedback"
    id: Mapped[uuid.UUID] = pk()
    policy_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("routing_policies.id", ondelete="SET NULL"), nullable=True
    )
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("workflows.id", ondelete="SET NULL"), nullable=True, index=True
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    agent_name: Mapped[str] = mapped_column(String(120), index=True)
    task_category: Mapped[str] = mapped_column(String(40), index=True)
    features: Mapped[list[Any]] = mapped_column(default=list)
    strategy: Mapped[str] = mapped_column(String(40))
    reward: Mapped[float] = mapped_column(Float)
    components: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()


class BenchmarkSuite(Base):
    __tablename__ = "benchmark_suites"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(Text, default="")
    task_count: Mapped[int] = mapped_column(Integer, default=0)
    tasks: Mapped[list[Any]] = mapped_column(default=list)
    created_at: Mapped[datetime] = created()
    runs: Mapped[list[BenchmarkRun]] = relationship(back_populates="suite")
    __table_args__ = (UniqueConstraint("name", "version"),)


class BenchmarkRun(Base):
    __tablename__ = "benchmark_runs"
    id: Mapped[uuid.UUID] = pk()
    suite_id: Mapped[uuid.UUID] = fk("benchmark_suites.id")
    batch_id: Mapped[str] = mapped_column(String(40), index=True)
    configuration: Mapped[str] = mapped_column(String(80), index=True)
    flags: Mapped[dict[str, Any]] = mapped_column(default=dict)
    seed: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="succeeded")
    metrics: Mapped[dict[str, Any]] = mapped_column(default=dict)
    per_task: Mapped[list[Any]] = mapped_column(default=list)
    environment: Mapped[dict[str, Any]] = mapped_column(default=dict)
    started_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = ts()
    suite: Mapped[BenchmarkSuite] = relationship(back_populates="runs")


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(20), default=e.ApprovalStatus.PENDING, index=True)
    decided_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = created()
    decided_at: Mapped[datetime | None] = ts()
    __table_args__ = (enum_check("status", e.ApprovalStatus),)


class GeneratedArtifact(Base):
    __tablename__ = "generated_artifacts"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID] = fk("workflows.id")
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(40), index=True)
    path: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(String(80), default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()


class AuditLog(Base):
    """Security-relevant decisions: tool permission checks, spawns, approvals, control actions."""

    __tablename__ = "audit_log"
    id: Mapped[uuid.UUID] = pk()
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(120), index=True)
    allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()
