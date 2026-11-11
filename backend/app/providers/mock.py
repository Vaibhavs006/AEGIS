"""Deterministic mock provider.

It implements each structured-reasoning step with explicit rules, so the whole system runs
without an API key and produces identical output for identical input. It is a rule-based
policy, not a language model: results obtained with it say nothing about LLM reasoning
quality. Token counts are estimates and cost is always zero.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from app.experiments.techniques import BASELINE, TECHNIQUES
from app.providers.base import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    ProviderError,
    Stopwatch,
    T,
    estimate_tokens,
)
from app.schemas import contracts as c
from app.schemas.enums import TaskCategory as Cat

Generator = Callable[[dict[str, Any]], BaseModel]


def _charter(ctx: dict[str, Any]) -> c.ProjectCharter:
    objective: str = ctx["objective"]
    lowered = objective.lower()
    imbalanced = any(word in lowered for word in ("imbalanc", "rare", "skew", "minority"))
    min_gain = float(ctx.get("constraints", {}).get("min_improvement", 0.02))
    metric = "pr_auc" if imbalanced else "roc_auc"
    return c.ProjectCharter(
        title=ctx.get("name") or objective[:60],
        objective_summary=objective.strip()[:600],
        problem_type="imbalanced_classification" if imbalanced else "classification",
        primary_metric=metric,
        success_criteria=[
            c.SuccessCriterion(
                metric=f"delta_{metric}",
                comparator=">=",
                threshold=min_gain,
                description=f"Selected model improves test {metric} over the baseline by at "
                f"least {min_gain} with a confidence interval that excludes zero.",
            ),
            c.SuccessCriterion(
                metric="metric_discrepancy",
                comparator="<=",
                threshold=1e-6,
                description="Every reported metric is reproduced from stored predictions.",
            ),
        ],
        deliverables=[
            "Baseline and candidate experiment results",
            "Leakage audit",
            "Independent adversarial review",
            "Reproducible technical report",
        ],
        constraints=[f"{k}={v}" for k, v in sorted(ctx.get("budget", {}).items())],
        requires_leakage_check=True,
        out_of_scope=["Claims about real-world populations", "Deployment of the model"],
    )


def _plan(ctx: dict[str, Any]) -> c.PlanOutput:
    budget = ctx.get("budget", {})

    def task(key: str, title: str, cat: Cat, deps: list[str], out: str, **kw: Any) -> c.TaskSpec:
        return c.TaskSpec(key=key, title=title, category=cat, depends_on=deps, output_schema=out, **kw)

    tasks = [
        task(
            "research",
            "Survey techniques for the stated problem",
            Cat.RESEARCH,
            [],
            "ResearchSummary",
            priority=8,
            complexity=0.4,
            acceptance_criteria=["every retrieved fact cites a stored source"],
        ),
        task(
            "dataset_prep",
            "Prepare the dataset and fix the split protocol",
            Cat.DATASET_PREP,
            [],
            "DatasetReport",
            priority=9,
            complexity=0.3,
            acceptance_criteria=["dataset checksum recorded", "both classes present"],
        ),
        task(
            "data_quality",
            "Audit the dataset for target leakage",
            Cat.DATA_QUALITY,
            ["dataset_prep"],
            "LeakageReport",
            priority=8,
            complexity=0.6,
            acceptance_criteria=["leakage checks executed on the stored dataset"],
        ),
        task(
            "hypotheses",
            "Formulate testable hypotheses",
            Cat.HYPOTHESIS,
            ["research", "dataset_prep"],
            "HypothesisSet",
            priority=7,
            complexity=0.5,
            acceptance_criteria=["each hypothesis names a variable and a validation strategy"],
        ),
        task(
            "experiment_design",
            "Design the baseline and candidate experiments",
            Cat.EXPERIMENT_DESIGN,
            ["hypotheses", "data_quality"],
            "ExperimentPlan",
            priority=7,
            complexity=0.5,
            acceptance_criteria=["flagged leakage features are excluded from every experiment"],
        ),
    ]
    eval_deps = ["experiment_design"]
    if int(budget.get("optuna_trials", 0)) > 0:
        tasks.append(
            task(
                "optimization",
                "Optimise the strongest model family",
                Cat.OPTIMIZATION,
                ["experiment_design"],
                "ExperimentResult",
                priority=5,
                complexity=0.9,
                acceptance_criteria=["adaptive search is compared with random search"],
            )
        )
        eval_deps = ["optimization"]
    tasks += [
        task(
            "evaluation",
            "Evaluate results against the baseline",
            Cat.EVALUATION,
            eval_deps,
            "EvaluationReport",
            priority=6,
            complexity=0.6,
            acceptance_criteria=["metrics recomputed from predictions", "selection on validation"],
        ),
        task(
            "review",
            "Adversarial review of the conclusions",
            Cat.ADVERSARIAL_REVIEW,
            ["evaluation"],
            "ReviewReport",
            priority=6,
            complexity=0.7,
            acceptance_criteria=["every claim checked against stored evidence"],
        ),
        task(
            "memory_curation",
            "Store lessons in organisational memory",
            Cat.MEMORY_CURATION,
            ["review"],
            "MemoryCurationReport",
            priority=3,
            complexity=0.3,
        ),
        task(
            "report",
            "Write the reproducible technical report",
            Cat.REPORTING,
            ["memory_curation"],
            "ReportOutput",
            priority=3,
            complexity=0.4,
            acceptance_criteria=["report contains only measured results"],
        ),
    ]
    return c.PlanOutput(
        rationale="Research and data preparation run in parallel; experiments are expanded "
        "after design; evaluation and adversarial review gate the report.",
        tasks=tasks,
    )


def _team(ctx: dict[str, Any]) -> c.TeamProposal:
    categories = {t["category"] for t in ctx["tasks"]}
    templates: dict[str, dict[str, Any]] = {t["template"]: t for t in ctx["templates"]}
    wanted: list[tuple[str, str]] = []
    if Cat.OPTIMIZATION in categories:
        wanted.append(("optimization_specialist", "plan contains a hyperparameter search task"))
    if ctx.get("requires_leakage_check"):
        wanted.append(("dataset_quality_specialist", "charter requires a leakage audit"))
    wanted += [(name, reason) for name, reason in ctx.get("requested", [])]
    specialists = []
    for name, reason in wanted[: int(ctx.get("slots", 0))]:
        if name in templates:
            specialists.append(c.AgentSpecProposal(**templates[name], reason=reason))
    return c.TeamProposal(
        specialists=specialists,
        rationale=f"{len(specialists)} specialist(s) requested for {sorted(categories)}",
    )


def _research(ctx: dict[str, Any]) -> c.ResearchSummary:
    evidence: list[c.EvidenceItem] = []
    weight: dict[str, float] = {}
    for doc in ctx["documents"]:
        for claim in doc["claims"]:
            evidence.append(
                c.EvidenceItem(
                    source_ref=doc["id"],
                    title=doc["title"],
                    citation=doc["citation"],
                    claim=claim["text"],
                    kind="retrieved_fact",
                    relevance=round(min(1.0, max(0.0, doc["score"])), 4),
                    quality=doc["quality"],
                    techniques=claim["supports"],
                    cautions=claim["cautions"],
                )
            )
            for technique in claim["supports"]:
                weight[technique] = weight.get(technique, 0.0) + doc["score"] * doc["quality"]
    ranked = sorted(weight, key=lambda t: (-weight[t], t))
    if ranked:
        evidence.append(
            c.EvidenceItem(
                source_ref="",
                title="Analyst interpretation",
                citation="",
                claim="The retrieved sources disagree on whether resampling helps; its effect "
                "appears to depend on the learner, so it should be tested rather than assumed.",
                kind="interpretation",
                relevance=0.5,
                quality=0.4,
            )
        )
    return c.ResearchSummary(
        query=ctx["query"],
        evidence=evidence,
        candidate_techniques=ranked,
        limitations=[
            "Sources come from a bundled knowledge base of paraphrased summaries, not live "
            "retrieval; they must be checked against the original publications.",
            "No source reports results on this dataset.",
        ],
        provider=ctx["provider"],
        retrieved_count=len(ctx["documents"]),
    )


def _hypotheses(ctx: dict[str, Any]) -> c.HypothesisSet:
    evidence = ctx["evidence"]
    hypotheses: list[c.HypothesisSpec] = []
    rejected: list[dict[str, str]] = []
    for technique in ctx["candidate_techniques"]:
        spec = TECHNIQUES.get(technique)
        if spec is None:
            rejected.append({"technique": technique, "reason": "no executable comparison is defined for it"})
            continue
        if len(hypotheses) >= int(ctx["max_hypotheses"]):
            rejected.append({"technique": technique, "reason": "outside the experiment budget"})
            continue
        metric = spec["metric"]
        hypotheses.append(
            c.HypothesisSpec(
                key=f"h{len(hypotheses) + 1}",
                statement=f"{spec['label']} achieves higher test {metric} than an unweighted "
                "logistic regression baseline on this dataset.",
                independent_variable=spec["variable"],
                dependent_variable=f"test {metric}",
                comparison=f"{spec['label']} vs baseline on identical train/validation/test "
                "partitions and identical features",
                expected_outcome=spec["expected"],
                confounders=spec["confounders"],
                validation_strategy=f"Paired comparison of test {metric} against the baseline; "
                "supported only if the confidence interval of the difference excludes zero.",
                technique=technique,
                metric=metric,
                supporting_sources=sorted({e["source_ref"] for e in evidence if technique in e["techniques"]}),
                contradicting_sources=sorted({e["source_ref"] for e in evidence if technique in e["cautions"]}),
            )
        )
    if not hypotheses:
        raise ProviderError("no testable hypothesis could be formed from the evidence")
    return c.HypothesisSet(hypotheses=hypotheses, rejected=rejected)


def _experiment_plan(ctx: dict[str, Any]) -> c.ExperimentPlan:
    common = {
        "target": ctx["target"],
        "excluded_features": ctx["excluded_features"],
        "selection_metric": ctx["primary_metric"],
        "seed": 0,
        "split_seed": int(ctx.get("split_seed", 42)),
    }
    baseline = c.ExperimentSpec(
        key="baseline", name="Logistic regression baseline", kind="baseline", **BASELINE, **common
    )
    candidates = [
        c.ExperimentSpec(
            key=f"cand_{h['key']}_{h['technique']}"[:60],
            name=TECHNIQUES[h["technique"]]["label"],
            kind="candidate",
            hypothesis_key=h["key"],
            **{**BASELINE, **TECHNIQUES[h["technique"]]["config"]},
            **common,
        )
        for h in ctx["hypotheses"]
    ]
    return c.ExperimentPlan(
        baseline=baseline,
        candidates=candidates,
        protocol=[
            "Stratified 60/20/20 train/validation/test split with a fixed split seed.",
            "Preprocessing and resampling are fitted on the training partition only.",
            "Model and threshold selection use the validation partition.",
            "The test partition is used once per configuration, for reporting only.",
        ],
        selection_rule=f"highest validation {ctx['primary_metric']}",
    )


def _critique(ctx: dict[str, Any]) -> c.Critique:
    facts = [str(f) for f in ctx.get("facts", [])]
    concerns = [str(x) for x in ctx.get("concerns", [])]
    return c.Critique(
        narrative=str(ctx.get("summary") or (" ".join(facts) if facts else "No material observations.")),
        concerns=concerns,
        confidence=0.5,
    )


GENERATORS: dict[str, Generator] = {
    "ProjectCharter": _charter,
    "PlanOutput": _plan,
    "TeamProposal": _team,
    "ResearchSummary": _research,
    "HypothesisSet": _hypotheses,
    "ExperimentPlan": _experiment_plan,
    "Critique": _critique,
}


class MockProvider(LLMProvider):
    name = "mock"
    model = "mock-deterministic-1"

    def generate(self, request: LLMRequest, schema: type[T]) -> LLMResponse[T]:
        generator = GENERATORS.get(schema.__name__)
        if generator is None:
            raise ProviderError(f"mock provider has no rule for schema {schema.__name__}")
        with Stopwatch() as timer:
            output = generator(request.context)
        if not isinstance(output, schema):
            raise ProviderError(f"mock rule returned {type(output).__name__}")
        prompt_text = request.system + request.prompt + json.dumps(request.context, default=str)
        usage = LLMUsage(
            model=self.model,
            input_tokens=estimate_tokens(prompt_text),
            output_tokens=estimate_tokens(output.model_dump_json()),
            latency_ms=timer.ms,
            cost_usd=0.0,
            estimated=True,
        )
        return LLMResponse(output=output, usage=usage)
