import { fmtMetric, humanize } from "../services/format";
import type { AgentMessage, Dict, RunEvent } from "../types/api";

const str = (value: unknown): string => (typeof value === "string" ? value : value === null || value === undefined ? "" : JSON.stringify(value));

/** One-line, factual description of a workflow event built only from its payload. */
export function describeEvent(event: RunEvent): string {
  const p = event.payload ?? {};
  switch (event.type) {
    case "workflow.status":
      return `Workflow is ${str(p.status)}`;
    case "workflow.control":
      return `Operator requested ${str(p.requested)}`;
    case "team.formed":
      return p.single_agent ? "Team formed: single generalist agent" : "Team formed: core multi-agent team";
    case "graph.updated":
      return `${str(p.by) || "system"} added ${Array.isArray(p.added) ? p.added.length : 0} task(s): ${Array.isArray(p.added) ? p.added.join(", ") : ""}`;
    case "task.status":
      return `${str(p.key)}: ${str(p.from)} → ${str(p.to)}${p.retry_count ? ` (retry ${str(p.retry_count)})` : ""}${p.reason ? ` — ${str(p.reason)}` : ""}`;
    case "agent.message":
      return `${str(p.from)} → ${str(p.to)}: ${humanize(str(p.type)).toLowerCase()}${p.task ? ` (${str(p.task)})` : ""}`;
    case "commander.allocation": {
      const allocation = (p.allocation ?? {}) as Dict;
      const parts = Object.entries(allocation).map(([k, v]) => `${k.replace(/_/g, " ")} ${str(v)}`);
      return `Budget allocated by ${str(p.method).replace(/_/g, " ")}: ${parts.join(", ")} (${str(p.remaining_runs)} runs remaining)`;
    }
    case "experiment.started":
      return `${str(p.experiment)} started${p.trial !== null && p.trial !== undefined ? ` · trial ${str(p.trial)}` : ""}${p.sampler ? ` · ${str(p.sampler)}` : ""}`;
    case "experiment.finished": {
      const test = (p.test ?? {}) as Record<string, number>;
      const metric = typeof test.pr_auc === "number" ? ` · test PR-AUC ${fmtMetric(test.pr_auc)}` : "";
      return `${str(p.experiment)} ${str(p.status)}${typeof p.duration_s === "number" ? ` in ${p.duration_s.toFixed(1)} s` : ""}${metric}${p.simulated ? " · simulated" : ""}`;
    }
    case "routing.policy_updated":
      return `Routing policy updated${p.version !== undefined ? ` to v${str(p.version)}` : ""}${p.n_updates !== undefined ? ` · ${str(p.n_updates)} updates` : ""}`;
    case "agent.spawn_rejected":
      return `Specialist ${str(p.template)} rejected: ${str(p.reason)}`;
    case "commander.refinement_skipped":
      return `Refinement round ${str(p.round)} skipped: ${str(p.reason)}`;
    default: {
      const text = JSON.stringify(p);
      return text.length > 160 ? `${text.slice(0, 160)}…` : text;
    }
  }
}

export function eventTone(event: RunEvent): "ok" | "bad" | "warn" | "accent" | "neutral" {
  const p = event.payload ?? {};
  const to = event.type === "task.status" ? str(p.to) : event.type === "workflow.status" || event.type === "experiment.finished" ? str(p.status) : "";
  if (to === "failed" || event.type === "agent.spawn_rejected") return "bad";
  if (to === "retrying" || to === "blocked" || to === "paused" || to === "timeout" || to === "cancelled") return "warn";
  if (to === "succeeded") return "ok";
  if (to === "running") return "accent";
  return "neutral";
}

export const MESSAGE_LABEL: Record<string, string> = {
  task_assignment: "Assignment",
  status_update: "Status",
  result_handoff: "Hand-off",
  failure_notification: "Failure",
  review_finding: "Review finding",
  agent_spawned: "Spawn",
  directive: "Directive",
};

export function messageTone(type: string): "ok" | "bad" | "warn" | "accent" | "neutral" | "violet" {
  switch (type) {
    case "failure_notification":
      return "bad";
    case "review_finding":
      return "warn";
    case "agent_spawned":
      return "violet";
    case "directive":
      return "accent";
    case "result_handoff":
      return "ok";
    default:
      return "neutral";
  }
}

/** Readable body of an inter-agent message, from the payload fields the backend sends. */
export function describeMessage(message: AgentMessage): string {
  const p = message.payload ?? {};
  switch (message.type) {
    case "task_assignment":
      return `${str(p.title)}${p.routing ? ` · ${str(p.routing)} routing` : ""}${p.attempt ? ` · attempt ${str(p.attempt)}` : ""}`;
    case "result_handoff": {
      const extras = Object.entries(p)
        .filter(([k, v]) => k !== "schema" && k !== "narrative" && (typeof v === "number" || typeof v === "string" || typeof v === "boolean"))
        .map(([k, v]) => `${k.replace(/^n_/, "").replace(/_/g, " ")}: ${str(v)}`);
      return `${str(p.schema)}${extras.length ? ` · ${extras.join(" · ")}` : ""}${p.narrative ? ` — ${str(p.narrative)}` : ""}`;
    }
    case "review_finding":
      return `[${str(p.severity)}] ${str(p.check)}: ${str(p.detail)}`;
    case "agent_spawned":
      return `${str(p.role)} — ${str(p.reason)}${Array.isArray(p.tools) ? ` · tools: ${p.tools.join(", ")}` : ""}`;
    case "directive":
      return `${str(p.action)}${p.trigger ? ` (triggered by ${str(p.trigger)})` : ""}${p.refinement_round ? ` · refinement round ${str(p.refinement_round)}` : ""}`;
    case "failure_notification":
      return str(p.error ?? p.reason ?? p.detail) || JSON.stringify(p);
    default:
      return JSON.stringify(p);
  }
}
