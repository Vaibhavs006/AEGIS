import { Link } from "react-router-dom";
import { Badge, Card, Empty, KeyValue, PageHeader, ProvenanceBadges, Query, SimulatedBadge, Stat, StatusBadge } from "../components/ui";
import { useHealth, useOverview, useSystem } from "../hooks/queries";
import { fmtCompact, fmtCost, fmtDateTime, fmtDuration, fmtNumber, fmtPercent, humanize, shortId } from "../services/format";
import type { Overview, SystemInfo } from "../types/api";

function TaskStatusBar({ byStatus, total }: { byStatus: Record<string, number>; total: number }) {
  const order = ["succeeded", "running", "retrying", "blocked", "queued", "failed", "cancelled"];
  const colour: Record<string, string> = { succeeded: "bg-ok", running: "bg-accent", retrying: "bg-warn", blocked: "bg-warn", queued: "bg-ink-600", failed: "bg-bad", cancelled: "bg-ink-700" };
  const present = order.filter((s) => byStatus[s]);
  if (!total) return <p className="text-xs text-fg-faint">No tasks recorded yet.</p>;
  return (
    <div>
      <div className="flex h-2 rounded-full overflow-hidden bg-ink-700">
        {present.map((status) => (
          <div key={status} className={colour[status]} style={{ width: `${(byStatus[status] / total) * 100}%` }} title={`${humanize(status)}: ${byStatus[status]}`} />
        ))}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 mt-2.5">
        {present.map((status) => (
          <span key={status} className="inline-flex items-center gap-1.5 text-xs text-fg-muted">
            <span className={`h-2 w-2 rounded-sm ${colour[status]}`} />
            {humanize(status)} <span className="text-fg num">{byStatus[status]}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

function Dashboard({ data }: { data: Overview }) {
  const w = data.workflows;
  const mock = data.latest_runs.some((r) => r.provider === "mock");
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Active workflows" value={fmtNumber(w.running + w.paused + w.pending)} tone={w.running ? "accent" : undefined} hint={`${w.running} running · ${w.paused} paused · ${w.pending} pending`} />
        <Stat label="Completed workflows" value={fmtNumber(w.succeeded)} hint={`${w.total} total · ${w.cancelled} cancelled`} />
        <Stat label="Failed workflows" value={fmtNumber(w.failed)} tone={w.failed ? "bad" : undefined} hint={w.failed ? "See latest runs for the error" : "None recorded"} />
        <Stat label="Active agents" value={fmtNumber(data.agents.active)} tone={data.agents.active ? "accent" : undefined} hint={`${data.agents.instances} instances · ${data.agents.definitions} definitions`} />
        <Stat label="Experiments" value={fmtNumber(data.experiments.experiments)} hint={`${fmtNumber(data.experiments.sandbox_runs)} executions`} badge={data.experiments.simulated_runs > 0 ? <SimulatedBadge label={`${data.experiments.simulated_runs} simulated`} /> : undefined} />
        <Stat label="Task completion rate" value={fmtPercent(data.tasks.completion_rate, 1)} hint={data.tasks.completion_rate === null ? "No finished tasks yet" : `Succeeded share of finished tasks · ${data.tasks.total} total`} />
        <Stat label="Projects" value={fmtNumber(data.projects)} hint={`${data.memory_items} active memory items`} badge={data.demo_projects > 0 ? <SimulatedBadge label={`${data.demo_projects} demo`} /> : undefined} />
        <Stat label="Routing policy" value={data.routing_policy_version === null ? "—" : `v${data.routing_policy_version}`} hint={data.routing_policy_version === null ? "No learned policy yet" : "Active LinUCB policy version"} />
      </div>

      <div className="grid lg:grid-cols-3 gap-5">
        <Card title="Resource use" className="lg:col-span-1">
          <KeyValue
            items={[
              ["LLM calls", <span className="num">{fmtNumber(data.resources.llm_calls)}</span>],
              [
                <span className="inline-flex items-center gap-1.5">Tokens {mock && <SimulatedBadge label="Estimated" title="Runs on the mock provider report estimated token counts" />}</span>,
                <span className="num">{fmtCompact(data.resources.tokens)}</span>,
              ],
              ["Model cost", <span className="num">{fmtCost(data.resources.cost_usd)}</span>],
              ["Sandbox time (experiment runs)", <span className="num">{fmtDuration(data.experiments.sandbox_seconds)}</span>],
              ["Sandbox time (agent executions)", <span className="num">{fmtDuration(data.resources.agent_sandbox_seconds)}</span>],
              ["Sandbox executions", <span className="num">{fmtNumber(data.experiments.sandbox_runs)}</span>],
            ]}
          />
        </Card>
        <Card title="Tasks by status" className="lg:col-span-2">
          <TaskStatusBar byStatus={data.tasks.by_status} total={data.tasks.total} />
        </Card>
      </div>

      <Card title="Latest runs" bodyClass="p-0">
        {data.latest_runs.length === 0 ? (
          <Empty title="No runs yet" action={<Link to="/workspace" className="btn btn-primary">Open research workspace</Link>}>
            Launch a research run to populate this dashboard.
          </Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr>
                  <th className="th">Project</th>
                  <th className="th">Run</th>
                  <th className="th">Status</th>
                  <th className="th">Headline</th>
                  <th className="th">Review verdict</th>
                  <th className="th">Created</th>
                  <th className="th text-right">Wall time</th>
                </tr>
              </thead>
              <tbody>
                {data.latest_runs.map((run) => (
                  <tr key={run.id} className="hover:bg-ink-850">
                    <td className="td font-medium text-fg">
                      <Link to={`/workflow?run=${run.id}`} className="hover:text-accent-strong">{run.project ?? "Untitled project"}</Link>
                      <span className="ml-2 inline-flex gap-1 align-middle"><ProvenanceBadges provider={run.provider} executor={run.executor} /></span>
                    </td>
                    <td className="td font-mono text-fg-muted">{shortId(run.id)}</td>
                    <td className="td"><StatusBadge status={run.status} /></td>
                    <td className="td max-w-md text-fg-muted">
                      {run.error ? <span className="text-bad">{run.error}</span> : (run.headline ?? <span className="text-fg-faint">{run.status === "running" ? "In progress" : "—"}</span>)}
                    </td>
                    <td className="td">{run.final_review_verdict ? <StatusBadge status={run.final_review_verdict} pulse={false} /> : <span className="text-fg-faint">—</span>}</td>
                    <td className="td num text-fg-muted whitespace-nowrap">{fmtDateTime(run.created_at)}</td>
                    <td className="td num text-right text-fg-muted">{fmtDuration(run.wall_seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

function SystemCard({ system }: { system: SystemInfo }) {
  const health = useHealth();
  return (
    <div className="grid md:grid-cols-2 gap-x-8 gap-y-4">
      <KeyValue
        items={[
          ["API health", health.isError ? <Badge tone="bad">unreachable</Badge> : <StatusBadge status={health.data?.status === "ok" ? "succeeded" : "pending"} pulse={false} />],
          ["Database check", health.data?.checks.database ?? "—"],
          ["Environment", system.environment],
          ["LLM provider", <span className="inline-flex items-center gap-1.5">{system.llm_provider}{system.llm_provider === "mock" && <SimulatedBadge label="Rule-based" title="The mock provider produces rule-based reasoning; no language model is called" />}</span>],
          ["Anthropic key configured", system.anthropic_key_configured ? "yes" : "no"],
          ["Research provider", system.research_provider],
          ["Embedding provider", system.embedding_provider],
        ]}
      />
      <KeyValue
        items={[
          ["Executor", <span className="inline-flex items-center gap-1.5">{system.executor}{system.executor === "mock" && <SimulatedBadge />}</span>],
          ["Sandbox", system.sandbox.available ? <Badge tone="ok">available</Badge> : <Badge tone="warn" title={system.sandbox.detail}>unavailable</Badge>],
          ...(!system.sandbox.available ? ([["Sandbox detail", system.sandbox.detail]] as [string, string][]) : []),
          ["Sandbox image", <span className="font-mono">{system.sandbox.policy.image ?? "—"}</span>],
          ["Sandbox limits", `${system.sandbox.policy.cpus ?? "—"} CPU · ${system.sandbox.policy.memory_mb ?? "—"} MB · ${system.sandbox.policy.timeout_s ?? "—"} s · network ${system.sandbox.policy.network ?? "—"}`],
          ["Execution mode", system.execution_mode],
          ["Database", system.database],
        ]}
      />
    </div>
  );
}

export default function OverviewPage() {
  const overview = useOverview();
  const system = useSystem();
  return (
    <>
      <PageHeader title="Overview" subtitle="Aggregates computed from stored workflows, tasks and agent executions. Nothing on this page is seeded." />
      <Query query={overview} loadingLabel="Loading overview">{(data) => <Dashboard data={data} />}</Query>
      <Card title="System status" className="mt-5">
        <Query query={system} loadingLabel="Loading system status">{(data) => <SystemCard system={data} />}</Query>
      </Card>
    </>
  );
}
