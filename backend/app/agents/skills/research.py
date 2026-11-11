from __future__ import annotations

from sqlalchemy import delete, select

from app.agents.runtime import SkillContext, skill
from app.agents.skills import common
from app.database import models as m
from app.experiments.techniques import TECHNIQUES
from app.schemas.contracts import (
    DatasetReport,
    ExperimentPlan,
    HypothesisSet,
    LeakageReport,
    ResearchSummary,
)
from app.schemas.enums import EvidenceStance, MemoryKind
from app.schemas.enums import TaskCategory as C

# Prior applied to a technique per remembered outcome on earlier workflows. An
# inconclusive outcome counts a little in the direction of its measured effect, so a
# promising but unconfirmed technique is retried rather than dropped.
PRIOR_SUPPORTED = 1.0
PRIOR_REFUTED = -1.0
PRIOR_INCONCLUSIVE = 0.25


@skill(C.RESEARCH)
def research(ctx: SkillContext) -> ResearchSummary:
    query = (
        f"{ctx.project.objective} class imbalance resampling cost-sensitive learning "
        "evaluation metrics leakage model selection hyperparameter optimisation"
    )
    documents = ctx.tool("kb_search", query=query, k=int(ctx.param("kb_top_k", 8)))
    summary = ctx.llm(
        ResearchSummary,
        purpose="research_synthesis",
        prompt="Summarise the retrieved sources. Mark each statement as a retrieved fact "
        "(with its source), an interpretation, or unverified. Do not cite anything that "
        "is not in the retrieved documents.",
        context={
            "query": query,
            "documents": documents,
            "provider": documents[0]["provider"] if documents else "none",
        },
    )
    retrieved = {d["id"] for d in documents}
    fabricated = sorted({e.source_ref for e in summary.evidence if e.kind == "retrieved_fact"} - retrieved)
    if fabricated:
        raise ValueError(f"summary cites sources that were not retrieved: {fabricated}")
    return summary


def technique_priors(ctx: SkillContext) -> dict[str, float]:
    """Net outcome of each technique in earlier workflows, from procedural memory."""
    hits = ctx.tool(
        "memory_search",
        query="technique outcome imbalanced classification",
        kinds=[MemoryKind.PROCEDURAL],
        k=30,
        meta_filter={"type": "technique_outcome"},
    )
    priors: dict[str, float] = {}
    for hit in hits:
        meta = hit["meta"]
        technique = meta.get("technique")
        if not technique:
            continue
        if meta.get("status") == "supported":
            weight = PRIOR_SUPPORTED
        elif meta.get("status") == "refuted":
            weight = PRIOR_REFUTED
        else:
            delta = meta.get("delta") or 0.0
            weight = PRIOR_INCONCLUSIVE * (1 if delta > 0 else -1 if delta < 0 else 0)
        priors[technique] = priors.get(technique, 0.0) + weight
    return priors


@skill(C.HYPOTHESIS)
def hypotheses(ctx: SkillContext) -> HypothesisSet:
    summary = ctx.require(C.RESEARCH, ResearchSummary)
    report = ctx.require(C.DATASET_PREP, DatasetReport)
    priors = technique_priors(ctx)
    order = {t: i for i, t in enumerate(summary.candidate_techniques)}
    ranked = sorted(summary.candidate_techniques, key=lambda t: (-priors.get(t, 0.0), order[t]))
    result = ctx.llm(
        HypothesisSet,
        purpose="hypothesis_generation",
        prompt="Propose testable hypotheses. Each needs an independent and dependent "
        "variable, a comparison, an expected outcome, confounders and a validation "
        "strategy. Reject anything that cannot be tested with the available experiments.",
        context={
            "evidence": [e.model_dump(mode="json") for e in summary.evidence],
            "candidate_techniques": ranked,
            "technique_priors": priors,
            "max_hypotheses": int(ctx.budget.get("max_hypotheses", 4)),
            "primary_metric": common.charter(ctx).primary_metric,
            "dataset": {"positive_rate": report.positive_rate, "n_rows": report.n_rows},
        },
    )
    sources = {
        s.source_ref: s
        for s in ctx.session.scalars(select(m.EvidenceSource).where(m.EvidenceSource.workflow_id == ctx.workflow.id))
    }
    for hypothesis in result.hypotheses:
        if hypothesis.technique not in TECHNIQUES:
            raise ValueError(f"hypothesis {hypothesis.key} uses an unknown technique")
        cited = set(hypothesis.supporting_sources) | set(hypothesis.contradicting_sources)
        if cited - set(sources):
            raise ValueError(f"hypothesis {hypothesis.key} cites unknown sources")
    # Replace rows from an earlier attempt so a retry cannot duplicate hypotheses.
    old = ctx.session.scalars(select(m.Hypothesis.id).where(m.Hypothesis.workflow_id == ctx.workflow.id)).all()
    if old:
        ctx.session.execute(delete(m.HypothesisEvidence).where(m.HypothesisEvidence.hypothesis_id.in_(old)))
        ctx.session.execute(delete(m.Hypothesis).where(m.Hypothesis.id.in_(old)))
    for hypothesis in result.hypotheses:
        row = m.Hypothesis(
            workflow_id=ctx.workflow.id,
            key=hypothesis.key,
            statement=hypothesis.statement,
            independent_variable=hypothesis.independent_variable,
            dependent_variable=hypothesis.dependent_variable,
            comparison=hypothesis.comparison,
            expected_outcome=hypothesis.expected_outcome,
            confounders=hypothesis.confounders,
            validation_strategy=hypothesis.validation_strategy,
            verdict={"technique": hypothesis.technique, "metric": hypothesis.metric},
        )
        ctx.session.add(row)
        ctx.session.flush()
        links = [(ref, EvidenceStance.SUPPORTS) for ref in hypothesis.supporting_sources]
        links += [
            (ref, EvidenceStance.CONTRADICTS)
            for ref in hypothesis.contradicting_sources
            if ref not in hypothesis.supporting_sources
        ]
        for ref, stance in links:
            ctx.session.add(m.HypothesisEvidence(hypothesis_id=row.id, evidence_id=sources[ref].id, stance=stance))
    ctx.session.flush()
    return result


@skill(C.EXPERIMENT_DESIGN)
def experiment_design(ctx: SkillContext) -> ExperimentPlan:
    generation = int(ctx.task.input.get("generation", 0))
    leakage = ctx.result(C.DATA_QUALITY, LeakageReport)
    excluded = set(leakage.excluded_features if leakage else [])
    excluded |= set(ctx.task.input.get("extra_excluded", []))
    hypothesis_set = ctx.require(C.HYPOTHESIS, HypothesisSet)
    dataset = common.dataset(ctx)
    plan = ctx.llm(
        ExperimentPlan,
        purpose="experiment_design",
        prompt="Design a baseline and one candidate experiment per hypothesis. All "
        "experiments must share the split, exclude flagged features, and select on "
        "validation data only.",
        context={
            "hypotheses": [h.model_dump(mode="json") for h in hypothesis_set.hypotheses],
            "target": dataset.target,
            "excluded_features": sorted(excluded),
            "primary_metric": common.charter(ctx).primary_metric,
            "split_seed": int(ctx.workflow.config.get("split_seed", 42)),
        },
    )
    specs = [plan.baseline, *plan.candidates]
    for spec in specs:
        if not excluded <= set(spec.excluded_features):
            raise ValueError(f"experiment '{spec.key}' does not exclude flagged features")
        if spec.split_seed != plan.baseline.split_seed:
            raise ValueError(f"experiment '{spec.key}' uses a different split")
        if spec.target != dataset.target:
            raise ValueError(f"experiment '{spec.key}' uses the wrong target column")
    if len({s.key for s in specs}) != len(specs):
        raise ValueError("experiment keys are not unique")
    if generation:
        prefix = f"g{generation}_"
        plan = plan.model_copy(
            update={
                "baseline": plan.baseline.model_copy(update={"key": prefix + plan.baseline.key}),
                "candidates": [c.model_copy(update={"key": (prefix + c.key)[:60]}) for c in plan.candidates],
            }
        )
    return plan
