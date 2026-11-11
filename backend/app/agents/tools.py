"""Tool implementations registered in the typed registry."""

from __future__ import annotations

import hashlib
import io
import uuid
import zipfile
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.config import get_settings
from app.coordination.bus import audit
from app.database import models as m
from app.evaluation import leakage
from app.evaluation.verification import verify_run
from app.experiments import datasets, optimizer, tracker
from app.memory import store
from app.research.provider import get_research_provider
from app.schemas.contracts import ExperimentSpec
from app.schemas.enums import MemoryKind
from app.security.sanitize import detect_injection
from app.security.tools import ToolContext, ToolRegistry, ToolSpec


def _memory_enabled(ctx: ToolContext) -> bool:
    return bool(ctx.workflow.config.get("features", {}).get("memory", True))


def workflow_dataset(ctx: ToolContext) -> m.Dataset:
    project = ctx.session.get_one(m.Project, ctx.workflow.project_id)
    if project.dataset_id is None:
        raise RuntimeError("the project has no dataset yet; dataset preparation must run first")
    return ctx.session.get_one(m.Dataset, project.dataset_id)


class KbSearchInput(BaseModel):
    query: str = Field(min_length=3, max_length=2000)
    k: int = Field(8, ge=1, le=30)


def kb_search(ctx: ToolContext, args: KbSearchInput) -> list[dict[str, Any]]:
    provider = get_research_provider(get_settings().research_provider)
    documents = provider.search(args.query, args.k)
    out = []
    for doc in documents:
        suspicious = detect_injection(f"{doc.title} {doc.summary}")
        if suspicious:
            audit(
                ctx.session,
                actor="research_provider",
                action="untrusted_content.flagged",
                allowed=True,
                workflow_id=ctx.workflow.id,
                detail={"source": doc.id, "patterns": suspicious},
            )
        existing = ctx.session.scalar(
            select(m.EvidenceSource).where(
                m.EvidenceSource.workflow_id == ctx.workflow.id,
                m.EvidenceSource.provider == doc.provider,
                m.EvidenceSource.source_ref == doc.id,
            )
        )
        if existing is None:
            ctx.session.add(
                m.EvidenceSource(
                    workflow_id=ctx.workflow.id,
                    provider=doc.provider,
                    source_ref=doc.id,
                    title=doc.title,
                    citation=doc.citation,
                    url=doc.url,
                    snippet=doc.summary,
                    quality=doc.quality,
                    relevance=doc.score,
                    meta={
                        "techniques": doc.techniques,
                        "query": args.query,
                        "flagged_patterns": suspicious,
                        "paraphrased_summary": True,
                    },
                    retrieved_at=doc.retrieved_at,
                )
            )
        out.append(doc.as_context())
    ctx.session.flush()
    return out


class MemorySearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    kinds: list[MemoryKind] | None = None
    k: int = Field(5, ge=1, le=50)
    meta_filter: dict[str, Any] | None = None


def memory_search(ctx: ToolContext, args: MemorySearchInput) -> list[dict[str, Any]]:
    if not _memory_enabled(ctx):
        return []
    hits = store.search(
        ctx.session,
        args.query,
        kinds=args.kinds,
        k=args.k,
        project_id=ctx.workflow.project_id,
        meta_filter=args.meta_filter,
    )
    return [
        {
            "id": str(h.item.id),
            "kind": h.item.kind,
            "title": h.item.title,
            "content": h.item.content,
            "meta": h.item.meta,
            "score": round(h.score, 4),
            "similarity": round(h.similarity, 4),
            "source_workflow": str(h.item.workflow_id) if h.item.workflow_id else None,
        }
        for h in hits
        # Memory from the workflow that is still running is not prior experience.
        if h.item.workflow_id != ctx.workflow.id
    ]


class MemoryWriteInput(BaseModel):
    kind: MemoryKind
    title: str = Field(min_length=3, max_length=300)
    content: str = Field(min_length=3, max_length=20000)
    key: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    source_quality: float = Field(0.6, ge=0.0, le=1.0)


def memory_write(ctx: ToolContext, args: MemoryWriteInput) -> dict[str, Any]:
    if not _memory_enabled(ctx):
        return {"action": "disabled"}
    result = store.write(
        ctx.session,
        kind=args.kind,
        title=args.title,
        content=args.content,
        key=args.key,
        meta=args.meta,
        tags=args.tags,
        project_id=ctx.workflow.project_id,
        workflow_id=ctx.workflow.id,
        source=f"workflow:{ctx.workflow.id}",
        source_quality=args.source_quality,
    )
    return {"id": str(result.item.id), "action": result.action, "kind": args.kind, "title": args.title}


class LeakageAuditInput(BaseModel):
    depth: Literal["quick", "deep"] = "quick"


def leakage_audit(ctx: ToolContext, args: LeakageAuditInput) -> dict[str, Any]:
    dataset = workflow_dataset(ctx)
    frame = datasets.load_frame(dataset)
    return leakage.audit(frame, dataset.target, args.depth).model_dump(mode="json")


class SandboxRunInput(BaseModel):
    spec: ExperimentSpec
    experiment_key: str | None = None
    kind: str | None = None
    generation: int = 0
    hypothesis_key: str | None = None
    source: str | None = None
    force: bool = False


def sandbox_run(ctx: ToolContext, args: SandboxRunInput) -> m.ExperimentRun:
    dataset = workflow_dataset(ctx)
    hypothesis_id = None
    if args.hypothesis_key:
        hypothesis_id = ctx.session.scalar(
            select(m.Hypothesis.id).where(
                m.Hypothesis.workflow_id == ctx.workflow.id, m.Hypothesis.key == args.hypothesis_key
            )
        )
    experiment = tracker.get_or_create_experiment(
        ctx.session,
        workflow_id=ctx.workflow.id,
        task_id=ctx.task.id,
        dataset=dataset,
        spec=args.spec,
        key=args.experiment_key,
        kind=args.kind,
        generation=args.generation,
        hypothesis_id=hypothesis_id,
    )
    if args.source:
        experiment.search = {**experiment.search, "source": args.source}
    return tracker.execute_run(ctx.session, experiment, args.spec, dataset, force=args.force)


class SearchInput(BaseModel):
    base_spec: ExperimentSpec
    experiment_key: str
    sampler: Literal["tpe", "random"]
    n_trials: int = Field(ge=1, le=100)
    seed: int = 0
    metric: Literal["pr_auc", "roc_auc", "f1"] = "pr_auc"
    warm_start: dict[str, Any] | None = None
    generation: int = 0


def hyperparameter_search(ctx: ToolContext, args: SearchInput) -> tuple[list[m.ExperimentRun], list[float]]:
    dataset = workflow_dataset(ctx)
    experiment = tracker.get_or_create_experiment(
        ctx.session,
        workflow_id=ctx.workflow.id,
        task_id=ctx.task.id,
        dataset=dataset,
        spec=args.base_spec,
        key=args.experiment_key,
        kind="optimization",
        generation=args.generation,
    )
    runs, curve = optimizer.run_search(
        ctx.session,
        experiment,
        args.base_spec,
        dataset,
        sampler_name=args.sampler,
        n_trials=args.n_trials,
        seed=args.seed,
        metric=args.metric,
        warm_start=args.warm_start,
    )
    experiment = ctx.session.get_one(m.Experiment, experiment.id)
    experiment.search = {
        **experiment.search,
        "sampler": args.sampler,
        "n_trials": args.n_trials,
        "seed": args.seed,
        "metric": args.metric,
        "best_so_far": curve,
        "warm_start": args.warm_start,
    }
    return runs, curve


class VerifyInput(BaseModel):
    run_id: uuid.UUID


def verify_metrics(ctx: ToolContext, args: VerifyInput) -> tuple[dict[str, Any], float]:
    run = ctx.session.get_one(m.ExperimentRun, args.run_id)
    if run.workflow_id != ctx.workflow.id:
        raise PermissionError("run belongs to another workflow")
    return verify_run(run)


class ArtifactWriteInput(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,120}$")
    kind: str = Field(max_length=40)
    media_type: str = "text/plain"
    content: str | None = None
    bundle: dict[str, str] | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


def artifact_write(ctx: ToolContext, args: ArtifactWriteInput) -> m.GeneratedArtifact:
    directory = get_settings().artifacts_dir / str(ctx.workflow.id) / "generated"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / args.name
    if args.bundle is not None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for member, text in sorted(args.bundle.items()):
                archive.writestr(member, text)
        data = buffer.getvalue()
    elif args.content is not None:
        data = args.content.encode()
    else:
        raise ValueError("either content or bundle is required")
    path.write_bytes(data)
    artifact = ctx.session.scalar(
        select(m.GeneratedArtifact).where(
            m.GeneratedArtifact.workflow_id == ctx.workflow.id, m.GeneratedArtifact.name == args.name
        )
    ) or m.GeneratedArtifact(workflow_id=ctx.workflow.id, name=args.name, kind=args.kind, path=str(path))
    artifact.kind = args.kind
    artifact.media_type = args.media_type
    artifact.size_bytes = len(data)
    artifact.sha256 = hashlib.sha256(data).hexdigest()
    artifact.meta = args.meta
    ctx.session.add(artifact)
    ctx.session.flush()
    return artifact


class WebSearchInput(BaseModel):
    query: str = Field(min_length=3, max_length=500)


def web_search(ctx: ToolContext, args: WebSearchInput) -> list[dict[str, Any]]:
    raise RuntimeError(
        "no external search provider is configured; implement ResearchProvider with "
        "external=True and register it in app.research.provider"
    )


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()
    for spec in (
        ToolSpec("kb_search", "Search the configured research provider.", KbSearchInput, kb_search),
        ToolSpec("memory_search", "Retrieve organisational memory.", MemorySearchInput, memory_search),
        ToolSpec("memory_write", "Store an organisational memory item.", MemoryWriteInput, memory_write),
        ToolSpec("leakage_audit", "Audit the dataset for target leakage.", LeakageAuditInput, leakage_audit),
        ToolSpec("sandbox_run", "Execute an experiment in the sandbox.", SandboxRunInput, sandbox_run),
        ToolSpec(
            "hyperparameter_search",
            "Run an Optuna study; each trial is a sandbox run.",
            SearchInput,
            hyperparameter_search,
        ),
        ToolSpec("verify_metrics", "Recompute a run's metrics from predictions.", VerifyInput, verify_metrics),
        ToolSpec("artifact_write", "Store a generated deliverable.", ArtifactWriteInput, artifact_write),
        ToolSpec(
            "web_search",
            "Search the public web (external; needs approval).",
            WebSearchInput,
            web_search,
            requires_approval=True,
            external=True,
        ),
    ):
        registry.register(spec)
    return registry


REGISTRY = build_registry()
