"""Typed contracts exchanged between agents. Every task result is one of these models."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.enums import ReviewVerdict, Severity, TaskCategory


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- planning


class SuccessCriterion(Contract):
    metric: str
    comparator: Literal[">=", ">", "<=", "<"] = ">="
    threshold: float
    description: str = Field(min_length=5)


class ProjectCharter(Contract):
    title: str = Field(min_length=3)
    objective_summary: str = Field(min_length=10)
    problem_type: Literal["imbalanced_classification", "classification"]
    primary_metric: Literal["pr_auc", "roc_auc", "f1"]
    success_criteria: list[SuccessCriterion] = Field(min_length=1)
    deliverables: list[str] = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    requires_leakage_check: bool = True
    out_of_scope: list[str] = Field(default_factory=list)


class TaskSpec(Contract):
    key: str = Field(pattern=r"^[a-z0-9_]{2,60}$")
    title: str = Field(min_length=3)
    description: str = ""
    category: TaskCategory
    depends_on: list[str] = Field(default_factory=list)
    priority: int = Field(5, ge=1, le=10)
    complexity: float = Field(0.5, ge=0.0, le=1.0)
    output_schema: str
    acceptance_criteria: list[str] = Field(default_factory=list)
    input: dict[str, Any] = Field(default_factory=dict)


class PlanOutput(Contract):
    rationale: str
    tasks: list[TaskSpec] = Field(min_length=1)


# --------------------------------------------------------------------------- research


class EvidenceItem(Contract):
    source_ref: str
    title: str
    citation: str
    claim: str = Field(min_length=10)
    # retrieved_fact: stated by the source. interpretation: the analyst's reading.
    # unverified: plausible but not backed by a retrieved source.
    kind: Literal["retrieved_fact", "interpretation", "unverified"]
    relevance: float = Field(ge=0.0, le=1.0)
    quality: float = Field(ge=0.0, le=1.0)
    techniques: list[str] = Field(default_factory=list)
    cautions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _facts_need_sources(self) -> EvidenceItem:
        if self.kind == "retrieved_fact" and not self.source_ref:
            raise ValueError("a retrieved fact must reference its source")
        return self


class ResearchSummary(Contract):
    query: str
    evidence: list[EvidenceItem]
    candidate_techniques: list[str]
    limitations: list[str]
    provider: str
    retrieved_count: int


# --------------------------------------------------------------------------- hypotheses


class HypothesisSpec(Contract):
    key: str = Field(pattern=r"^h[0-9]+$")
    statement: str = Field(min_length=20)
    independent_variable: str = Field(min_length=3)
    dependent_variable: str = Field(min_length=3)
    comparison: str = Field(min_length=5)
    expected_outcome: str = Field(min_length=5)
    confounders: list[str] = Field(min_length=1)
    validation_strategy: str = Field(min_length=20)
    technique: str
    metric: Literal["pr_auc", "roc_auc", "f1"] = "pr_auc"
    supporting_sources: list[str] = Field(default_factory=list)
    contradicting_sources: list[str] = Field(default_factory=list)


class HypothesisSet(Contract):
    hypotheses: list[HypothesisSpec] = Field(min_length=1)
    rejected: list[dict[str, str]] = Field(default_factory=list)


# --------------------------------------------------------------------------- experiments

ModelFamily = Literal["logreg", "random_forest", "hist_gb"]


class ExperimentSpec(Contract):
    key: str = Field(pattern=r"^[a-z0-9_]{2,60}$")
    name: str
    kind: Literal["baseline", "candidate", "optimization", "replication"]
    hypothesis_key: str | None = None
    model: ModelFamily
    params: dict[str, float | int | str | None] = Field(default_factory=dict)
    class_weight: Literal["balanced"] | None = None
    resampling: Literal["none", "oversample", "undersample"] = "none"
    threshold: Literal["default", "tuned"] = "default"
    target: str
    excluded_features: list[str] = Field(default_factory=list)
    seed: int = 0
    split_seed: int = 42
    test_size: float = Field(0.2, gt=0.05, lt=0.5)
    val_size: float = Field(0.2, gt=0.05, lt=0.5)
    selection_metric: Literal["pr_auc", "roc_auc", "f1"] = "pr_auc"

    @field_validator("excluded_features")
    @classmethod
    def _sorted(cls, value: list[str]) -> list[str]:
        return sorted(set(value))


class ExperimentPlan(Contract):
    baseline: ExperimentSpec
    candidates: list[ExperimentSpec]
    protocol: list[str] = Field(min_length=1)
    selection_rule: str


class RunSummary(Contract):
    run_id: str
    seed: int
    status: str
    metrics: dict[str, Any]
    duration_s: float
    simulated: bool = False
    reused: bool = False
    trial_number: int | None = None
    sampler: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)


class ExperimentResult(Contract):
    experiment_key: str
    experiment_id: str
    kind: str
    runs: list[RunSummary]
    best_run_id: str | None
    best_spec: dict[str, Any] | None = None
    search: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class DatasetReport(Contract):
    dataset_id: str
    name: str
    checksum: str
    n_rows: int
    n_features: int
    target: str
    positive_rate: float
    missing_fraction: float
    feature_types: dict[str, int]
    synthetic: bool
    split_protocol: str
    notes: list[str] = Field(default_factory=list)


class LeakageFinding(Contract):
    check: str
    severity: Severity
    feature: str | None = None
    detail: str
    statistic: float | None = None


class LeakageReport(Contract):
    depth: Literal["quick", "deep"]
    findings: list[LeakageFinding]
    excluded_features: list[str]
    checks_run: list[str]


# --------------------------------------------------------------------------- evaluation


class ModelComparison(Contract):
    experiment_key: str
    name: str
    n_seeds: int
    val_metric: float
    test_metric: float
    test_metrics: dict[str, float]
    delta_vs_baseline: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    ci_method: str | None = None
    significant: bool | None = None
    metrics_verified: bool
    max_metric_discrepancy: float


class HypothesisVerdict(Contract):
    hypothesis_key: str
    status: Literal["supported", "refuted", "inconclusive"]
    rationale: str


class Claim(Contract):
    """A quantitative statement the report intends to make, with its evidence."""

    text: str
    experiment_key: str
    metric: str
    delta: float
    ci_low: float | None = None
    ci_high: float | None = None
    supported: bool
    basis: str


class EvaluationReport(Contract):
    primary_metric: str
    baseline_key: str
    selected_key: str
    selection_basis: str
    comparisons: list[ModelComparison]
    hypothesis_verdicts: list[HypothesisVerdict]
    claims: list[Claim]
    design: Literal["single_split", "repeated_splits"]
    n_splits: int
    failed_runs: list[str] = Field(default_factory=list)
    narrative: str = ""
    limitations: list[str]
    bootstrap_samples: int
    multiple_comparison_correction: str | None = None
    criteria_met: dict[str, bool] = Field(default_factory=dict)


class ReviewFinding(Contract):
    check: str
    severity: Severity
    claim: str | None = None
    detail: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    required_action: str | None = None


class ReviewReport(Contract):
    verdict: ReviewVerdict
    findings: list[ReviewFinding]
    required_actions: list[str]
    checks_run: list[str]
    reproduction: dict[str, Any] = Field(default_factory=dict)
    narrative: str = ""


class Critique(Contract):
    """Free-text reasoning returned by the model, kept apart from deterministic checks."""

    narrative: str
    concerns: list[str] = Field(default_factory=list)
    confidence: float = Field(0.5, ge=0.0, le=1.0)


# --------------------------------------------------------------------------- closing


class MemoryCurationReport(Contract):
    stored: list[dict[str, Any]]
    deduplicated: int
    superseded: int
    lessons: list[str]


class ReportOutput(Contract):
    artifact_ids: list[str]
    report_path: str
    sections: list[str]
    headline: str


class AgentSpecProposal(Contract):
    """Request to create a bounded specialist. Validated by app.agents.dynamic."""

    template: str
    name: str
    role: str
    objective: str = Field(min_length=10)
    capabilities: list[str] = Field(min_length=1)
    allowed_tools: list[str]
    model_tier: str = "specialist"
    parameters: dict[str, Any] = Field(default_factory=dict)
    output_schema: str = "*"
    budget: dict[str, float] = Field(default_factory=dict)
    evaluation_criterion: str = Field(min_length=5)
    reason: str = Field(min_length=5)


class TeamProposal(Contract):
    specialists: list[AgentSpecProposal]
    rationale: str


CONTRACTS: dict[str, type[Contract]] = {
    cls.__name__: cls
    for cls in (
        ProjectCharter,
        PlanOutput,
        ResearchSummary,
        HypothesisSet,
        ExperimentPlan,
        ExperimentResult,
        DatasetReport,
        LeakageReport,
        EvaluationReport,
        ReviewReport,
        Critique,
        MemoryCurationReport,
        ReportOutput,
        TeamProposal,
    )
}
