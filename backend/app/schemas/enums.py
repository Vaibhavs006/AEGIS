"""Enumerations shared by the database, the API and the agents."""

from __future__ import annotations

from enum import StrEnum


class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    BLOCKED = "blocked"
    RETRYING = "retrying"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_TASK_STATES = {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED}


class WorkflowStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowControl(StrEnum):
    NONE = "none"
    PAUSE = "pause"
    CANCEL = "cancel"


class TaskCategory(StrEnum):
    CHARTER = "charter"
    PLANNING = "planning"
    RESEARCH = "research"
    DATASET_PREP = "dataset_prep"
    DATA_QUALITY = "data_quality"
    HYPOTHESIS = "hypothesis"
    EXPERIMENT_DESIGN = "experiment_design"
    EXPERIMENT = "experiment"
    OPTIMIZATION = "optimization"
    REPLICATION = "replication"
    EVALUATION = "evaluation"
    ADVERSARIAL_REVIEW = "adversarial_review"
    MEMORY_CURATION = "memory_curation"
    REPORTING = "reporting"


class MessageType(StrEnum):
    TASK_ASSIGNMENT = "task_assignment"
    STATUS_UPDATE = "status_update"
    RESULT_HANDOFF = "result_handoff"
    FAILURE_NOTIFICATION = "failure_notification"
    REVIEW_FINDING = "review_finding"
    AGENT_SPAWNED = "agent_spawned"
    DIRECTIVE = "directive"


class AgentStatus(StrEnum):
    IDLE = "idle"
    BUSY = "busy"
    RETIRED = "retired"


class ExecutionStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class MemoryKind(StrEnum):
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"
    PERFORMANCE = "performance"


class MemoryStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class HypothesisStatus(StrEnum):
    PROPOSED = "proposed"
    SUPPORTED = "supported"
    REFUTED = "refuted"
    INCONCLUSIVE = "inconclusive"


class EvidenceStance(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    CONTEXT = "context"


class ExperimentKind(StrEnum):
    BASELINE = "baseline"
    CANDIDATE = "candidate"
    OPTIMIZATION = "optimization"
    REPLICATION = "replication"


class DatasetKind(StrEnum):
    SYNTHETIC = "synthetic"
    UPLOADED = "uploaded"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMEOUT = "timeout"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"


class ReviewVerdict(StrEnum):
    ACCEPT = "accept"
    REVISE = "revise"
    REJECT = "reject"


class Severity(StrEnum):
    INFO = "info"
    MINOR = "minor"
    MAJOR = "major"
    CRITICAL = "critical"
