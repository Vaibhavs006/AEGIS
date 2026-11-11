from __future__ import annotations

from app.agents.runtime import SkillContext, skill
from app.schemas.contracts import PlanOutput, ProjectCharter
from app.schemas.enums import TaskCategory as C


@skill(C.CHARTER)
def write_charter(ctx: SkillContext) -> ProjectCharter:
    project = ctx.project
    return ctx.llm(
        ProjectCharter,
        purpose="project_charter",
        prompt="Write a project charter with measurable success criteria for this objective.",
        context={
            "name": project.name,
            "objective": project.objective,
            "constraints": project.constraints,
            "budget": ctx.budget,
        },
    )


@skill(C.PLANNING)
def plan(ctx: SkillContext) -> PlanOutput:
    return ctx.llm(
        PlanOutput,
        purpose="task_graph",
        prompt="Decompose the charter into a dependency-aware task graph. Every task needs "
        "an output schema and acceptance criteria. Dependencies must form a DAG.",
        context={
            "charter": ctx.workflow.charter,
            "budget": ctx.budget,
            "limits": ctx.workflow.config.get("limits", {}),
        },
    )
