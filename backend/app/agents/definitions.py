"""Agent definitions as data. A new specialist is a new entry here or a row in the
database, never a new class. Behavioural differences come from `parameters`."""

from __future__ import annotations

from typing import Any

from app.schemas.enums import TaskCategory as C

ALL_INTERNAL_TOOLS = [
    "kb_search",
    "memory_search",
    "memory_write",
    "leakage_audit",
    "sandbox_run",
    "hyperparameter_search",
    "verify_metrics",
    "artifact_write",
]

CORE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "commander",
        "role": "Commander / Orchestrator",
        "objective": "Turn the objective into a charter, staff the team, monitor execution "
        "and decide when evidence is sufficient. Does not perform specialist work.",
        "capabilities": [C.CHARTER],
        "allowed_tools": ["memory_search"],
        "grantable_tools": ALL_INTERNAL_TOOLS,
        "model_tier": "planning",
        "can_spawn": True,
        "output_schema": "ProjectCharter",
        "evaluation_criterion": "Charter has measurable success criteria; workflow finishes within its budgets.",
    },
    {
        "name": "strategic_planner",
        "role": "Strategic Planner",
        "objective": "Decompose the charter into a dependency-aware task graph with expected "
        "outputs and acceptance criteria.",
        "capabilities": [C.PLANNING],
        "allowed_tools": [],
        "model_tier": "planning",
        "output_schema": "PlanOutput",
        "evaluation_criterion": "Plan is a valid DAG covering every charter deliverable.",
    },
    {
        "name": "research_analyst",
        "role": "Research Analyst",
        "objective": "Retrieve relevant techniques with provenance and separate retrieved "
        "facts from interpretation. Writes the final report from stored results.",
        "capabilities": [C.RESEARCH, C.REPORTING],
        "allowed_tools": ["kb_search", "memory_search", "artifact_write"],
        "model_tier": "research",
        "parameters": {"kb_top_k": 8, "charts": ["model_comparison"]},
        "evaluation_criterion": "Every retrieved fact cites a stored source.",
    },
    {
        "name": "hypothesis_scientist",
        "role": "Hypothesis Scientist",
        "objective": "Turn evidence into testable hypotheses with variables, comparisons, "
        "confounders and a validation strategy, and design the experiments that test them.",
        "capabilities": [C.HYPOTHESIS, C.EXPERIMENT_DESIGN],
        "allowed_tools": ["memory_search"],
        "model_tier": "research",
        "evaluation_criterion": "Each hypothesis is falsifiable by a planned experiment.",
    },
    {
        "name": "experiment_engineer",
        "role": "Experiment Engineer",
        "objective": "Render experiments as code and run them through the sandbox, recording "
        "configuration, outputs and artifacts.",
        "capabilities": [C.DATASET_PREP, C.EXPERIMENT, C.REPLICATION, C.OPTIMIZATION],
        "allowed_tools": ["sandbox_run", "hyperparameter_search"],
        "model_tier": "specialist",
        # A generalist engineer runs only a short search; see optimization_specialist.
        "parameters": {"max_trials": 3, "warm_start": False},
        "evaluation_criterion": "Runs succeed and reported metrics match stored predictions.",
    },
    {
        "name": "evaluation_scientist",
        "role": "Evaluation Scientist",
        "objective": "Verify metrics from predictions, compare models with the baseline, "
        "audit for leakage and state limitations.",
        "capabilities": [C.EVALUATION, C.DATA_QUALITY],
        "allowed_tools": ["verify_metrics", "leakage_audit", "memory_search"],
        "model_tier": "evaluation",
        "parameters": {"bootstrap_samples": 500, "leakage_depth": "quick", "correction": None},
        "evaluation_criterion": "Claims survive adversarial review.",
    },
    {
        "name": "adversarial_reviewer",
        "role": "Adversarial Reviewer",
        "objective": "Try to break the conclusions: recompute evidence independently, look "
        "for leakage, invalid comparisons, unsupported or cherry-picked claims.",
        "capabilities": [C.ADVERSARIAL_REVIEW],
        "allowed_tools": ["verify_metrics", "leakage_audit", "sandbox_run"],
        "model_tier": "review",
        "parameters": {"bootstrap_samples": 1000, "bootstrap_seed": 1729},
        "evaluation_criterion": "Planted flaws are detected; sound results are not rejected.",
    },
    {
        "name": "memory_curator",
        "role": "Memory Curator",
        "objective": "Extract reusable knowledge from the finished workflow and store it "
        "with provenance, deduplicated and versioned.",
        "capabilities": [C.MEMORY_CURATION],
        "allowed_tools": ["memory_write", "memory_search"],
        "model_tier": "specialist",
        "evaluation_criterion": "Stored items are retrievable and non-duplicated.",
    },
]

# Catalogue of specialists the Commander may create. A spawned agent can never receive
# more than its template allows, and never more than its creator may grant.
SPECIALIST_TEMPLATES: dict[str, dict[str, Any]] = {
    "optimization_specialist": {
        "name": "optimization_specialist",
        "role": "Optimization Specialist",
        "objective": "Run adaptive hyperparameter search on the strongest model family and "
        "compare it with random search under an equal trial budget.",
        "capabilities": [C.OPTIMIZATION],
        "allowed_tools": ["hyperparameter_search", "memory_search"],
        "model_tier": "specialist",
        "parameters": {"max_trials": 40, "warm_start": True},
        "budget": {"max_sandbox_runs": 40},
        "evaluation_criterion": "Best validation metric improves on the untuned model.",
    },
    "dataset_quality_specialist": {
        "name": "dataset_quality_specialist",
        "role": "Dataset Quality Specialist",
        "objective": "Run the deep leakage audit: non-linear single-feature checks, duplicate "
        "rows, pure categories and identifier-like columns.",
        "capabilities": [C.DATA_QUALITY],
        "allowed_tools": ["leakage_audit", "memory_search"],
        "model_tier": "evaluation",
        "parameters": {"leakage_depth": "deep"},
        "budget": {"max_sandbox_runs": 0},
        "evaluation_criterion": "Planted leaks are found without excluding clean features.",
    },
    "statistical_analysis_specialist": {
        "name": "statistical_analysis_specialist",
        "role": "Statistical Analysis Specialist",
        "objective": "Evaluate comparisons with larger resamples and multiple-comparison correction.",
        "capabilities": [C.EVALUATION],
        "allowed_tools": ["verify_metrics", "memory_search"],
        "model_tier": "evaluation",
        "parameters": {"bootstrap_samples": 2000, "correction": "bonferroni"},
        "budget": {"max_sandbox_runs": 0},
        "evaluation_criterion": "Claims survive adversarial review.",
    },
    "literature_review_specialist": {
        "name": "literature_review_specialist",
        "role": "Literature Review Specialist",
        "objective": "Retrieve a wider set of sources, including cautionary evidence.",
        "capabilities": [C.RESEARCH],
        "allowed_tools": ["kb_search", "memory_search"],
        "model_tier": "research",
        "parameters": {"kb_top_k": 14},
        "budget": {"max_sandbox_runs": 0},
        "evaluation_criterion": "Every retrieved fact cites a stored source.",
    },
    "visualization_specialist": {
        "name": "visualization_specialist",
        "role": "Visualization Specialist",
        "objective": "Write the report with charts for model comparison, search history and replication spread.",
        "capabilities": [C.REPORTING],
        "allowed_tools": ["artifact_write"],
        "model_tier": "specialist",
        "parameters": {"charts": ["model_comparison", "search_history", "replication"]},
        "budget": {"max_sandbox_runs": 0},
        "evaluation_criterion": "Charts are generated from stored results only.",
    },
}

# Used by the single-agent baseline: one agent holding every capability and tool, with
# the generalist parameters of the core agents.
GENERALIST_DEFINITION: dict[str, Any] = {
    "name": "generalist",
    "role": "Generalist (single-agent baseline)",
    "objective": "Perform every task in the workflow alone.",
    "capabilities": [c for c in C],
    "allowed_tools": ALL_INTERNAL_TOOLS,
    "model_tier": "specialist",
    "parameters": {
        "kb_top_k": 8,
        "max_trials": 3,
        "warm_start": False,
        "bootstrap_samples": 500,
        "leakage_depth": "quick",
        "correction": None,
        "bootstrap_seed": 0,
        "charts": ["model_comparison"],
    },
    "evaluation_criterion": "Baseline for comparison.",
}
