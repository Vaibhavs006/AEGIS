"""Agent registry: definitions in the database, instances per workflow, bounded spawning."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.definitions import CORE_DEFINITIONS, SPECIALIST_TEMPLATES
from app.coordination.bus import audit, send
from app.database import models as m
from app.schemas.contracts import AgentSpecProposal
from app.schemas.enums import MessageType


class SpawnRejected(PermissionError):
    """A request to create an agent violated a limit or a permission rule."""


def upsert_definition(session: Session, spec: dict[str, Any], *, dynamic: bool = False) -> m.AgentDefinition:
    """Return the stored definition matching `spec`, creating a new version if it changed."""
    latest = session.scalar(
        select(m.AgentDefinition)
        .where(m.AgentDefinition.name == spec["name"])
        .order_by(m.AgentDefinition.version.desc())
    )
    fields = {
        "role": spec["role"],
        "objective": spec["objective"],
        "capabilities": [str(c.value if hasattr(c, "value") else c) for c in spec["capabilities"]],
        "allowed_tools": sorted(spec.get("allowed_tools", [])),
        "grantable_tools": sorted(spec.get("grantable_tools", [])),
        "model_tier": spec.get("model_tier", "specialist"),
        "parameters": spec.get("parameters", {}),
        "output_schema": spec.get("output_schema", "*"),
        "budget": spec.get("budget", {}),
        "evaluation_criterion": spec.get("evaluation_criterion", ""),
        "can_spawn": bool(spec.get("can_spawn", False)),
        "is_dynamic": dynamic,
        "system_prompt": spec.get(
            "system_prompt",
            f"You are the {spec['role']} of AEGIS, an autonomous research organisation. "
            f"{spec['objective']} Report only what the provided data supports.",
        ),
    }
    if latest is not None and all(getattr(latest, k) == v for k, v in fields.items()):
        return latest
    definition = m.AgentDefinition(name=spec["name"], version=(latest.version + 1) if latest else 1, **fields)
    session.add(definition)
    session.flush()
    return definition


def instantiate(
    session: Session,
    workflow: m.Workflow,
    definition: m.AgentDefinition,
    *,
    parent: m.AgentInstance | None = None,
    reason: str | None = None,
) -> m.AgentInstance:
    existing = session.scalar(
        select(m.AgentInstance).where(
            m.AgentInstance.workflow_id == workflow.id, m.AgentInstance.name == definition.name
        )
    )
    if existing is not None:
        return existing
    limits = workflow.config.get("limits", {})
    count = session.scalar(
        select(func.count()).select_from(m.AgentInstance).where(m.AgentInstance.workflow_id == workflow.id)
    )
    if (count or 0) >= int(limits.get("max_agents", 12)):
        raise SpawnRejected(f"agent limit reached ({count})")
    depth = (parent.depth + 1) if parent else 0
    if depth > int(limits.get("max_delegation_depth", 2)):
        raise SpawnRejected(f"delegation depth {depth} exceeds the limit")
    instance = m.AgentInstance(
        workflow_id=workflow.id,
        definition_id=definition.id,
        name=definition.name,
        parent_instance_id=parent.id if parent else None,
        depth=depth,
        spawn_reason=reason,
    )
    instance.definition = definition
    session.add(instance)
    session.flush()
    return instance


def core_team(session: Session, workflow: m.Workflow, names: list[str] | None = None) -> dict[str, m.AgentInstance]:
    """Create the core team. The Commander is the root; everyone else reports to it."""
    team: dict[str, m.AgentInstance] = {}
    commander: m.AgentInstance | None = None
    for spec in CORE_DEFINITIONS:
        if names is not None and spec["name"] not in names:
            continue
        definition = upsert_definition(session, spec)
        instance = instantiate(session, workflow, definition, parent=commander)
        team[spec["name"]] = instance
        if spec["name"] == "commander":
            commander = instance
    return team


def spawn_specialist(
    session: Session,
    workflow: m.Workflow,
    creator: m.AgentInstance,
    proposal: AgentSpecProposal,
) -> m.AgentInstance:
    """Create a bounded specialist. Every rejection is audited."""

    def reject(reason: str) -> SpawnRejected:
        audit(
            session,
            actor=creator.name,
            action="agent.spawn",
            allowed=False,
            workflow_id=workflow.id,
            detail={"template": proposal.template, "reason": reason},
        )
        return SpawnRejected(reason)

    if not creator.definition.can_spawn:
        raise reject(f"{creator.name} is not permitted to create agents")
    template = SPECIALIST_TEMPLATES.get(proposal.template)
    if template is None:
        raise reject(f"unknown specialist template '{proposal.template}'")
    excess_tools = set(proposal.allowed_tools) - set(template["allowed_tools"])
    if excess_tools:
        raise reject(f"tools {sorted(excess_tools)} exceed the template")
    ungrantable = set(proposal.allowed_tools) - set(creator.definition.grantable_tools)
    if ungrantable:
        raise reject(f"{creator.name} cannot grant tools {sorted(ungrantable)}")
    template_caps = {str(c.value) for c in template["capabilities"]}
    if not set(proposal.capabilities) <= template_caps:
        raise reject("capabilities exceed the template")
    if set(proposal.parameters) - set(template["parameters"]):
        raise reject("unknown parameters")
    for key, ceiling in template.get("budget", {}).items():
        if proposal.budget.get(key, 0) > ceiling:
            raise reject(f"budget '{key}' exceeds the template ceiling {ceiling}")
    definition = upsert_definition(
        session,
        {
            **template,
            "name": template["name"],
            "objective": proposal.objective,
            "capabilities": proposal.capabilities,
            "allowed_tools": proposal.allowed_tools,
            "parameters": {**template["parameters"], **proposal.parameters},
            "budget": {**template.get("budget", {}), **proposal.budget},
            "evaluation_criterion": proposal.evaluation_criterion,
            # Spawned agents can neither create agents nor grant tools.
            "can_spawn": False,
            "grantable_tools": [],
        },
        dynamic=True,
    )
    try:
        instance = instantiate(session, workflow, definition, parent=creator, reason=proposal.reason)
    except SpawnRejected as exc:
        raise reject(str(exc)) from exc
    audit(
        session,
        actor=creator.name,
        action="agent.spawn",
        allowed=True,
        workflow_id=workflow.id,
        detail={"agent": instance.name, "tools": definition.allowed_tools, "reason": proposal.reason},
    )
    send(
        session,
        workflow.id,
        MessageType.AGENT_SPAWNED,
        sender=creator,
        recipient=instance,
        payload={"role": definition.role, "reason": proposal.reason, "tools": definition.allowed_tools},
    )
    return instance


def template_as_proposal_fields(name: str) -> dict[str, Any]:
    """Template rendered in the shape of an AgentSpecProposal (minus `reason`)."""
    template = SPECIALIST_TEMPLATES[name]
    return {
        "template": name,
        "name": template["name"],
        "role": template["role"],
        "objective": template["objective"],
        "capabilities": [str(c.value) for c in template["capabilities"]],
        "allowed_tools": template["allowed_tools"],
        "model_tier": template["model_tier"],
        "parameters": template["parameters"],
        "budget": template.get("budget", {}),
        "evaluation_criterion": template["evaluation_criterion"],
    }
