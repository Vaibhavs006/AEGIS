import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Background, Controls, Handle, MiniMap, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { Drawer, DrawerSection } from "../components/Drawer";
import { JsonView } from "../components/JsonView";
import { RunScope } from "../components/RunScope";
import { Badge, Card, Empty, InlineError, KeyValue, Notice, PageHeader, Query, STATUS_HEX, Spinner, StatusBadge, Tabs, cx } from "../components/ui";
import { describeEvent, eventTone } from "../features/describe";
import { useRunContext } from "../features/RunContext";
import { useApprovals, useAudit, useTasks } from "../hooks/queries";
import { api } from "../services/api";
import { fmtDateTime, fmtDuration, fmtMetric, fmtTime, humanize, secondsBetween } from "../services/format";
import { layoutDag } from "../services/layout";
import type { Approval, LinUcbScore, Run, RunEvent, Task, TaskGraph } from "../types/api";

const NODE = { nodeWidth: 208, nodeHeight: 66, gapX: 44, gapY: 14 };
const STATUS_ORDER = ["running", "retrying", "blocked", "failed", "queued", "succeeded", "cancelled"];

type TaskNodeData = { task: Task; selected: boolean };

function TaskNode({ data }: NodeProps<Node<TaskNodeData>>) {
  const { task, selected } = data;
  const colour = STATUS_HEX[task.status] ?? "#6b7584";
  return (
    <div
      className={cx("rounded-md bg-ink-850 border border-ink-600 pl-3 pr-2.5 py-1.5 text-left relative overflow-hidden", selected && "ring-2 ring-accent", task.status === "cancelled" && "opacity-60")}
      style={{ width: NODE.nodeWidth, height: NODE.nodeHeight, borderColor: task.status === "queued" || task.status === "succeeded" || task.status === "cancelled" ? undefined : colour }}
    >
      <span className={cx("absolute left-0 top-0 bottom-0 w-1", task.status === "running" && "animate-pulse")} style={{ background: colour }} />
      <Handle type="target" position={Position.Left} />
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-2xs text-fg truncate" title={task.key}>{task.key}</span>
        <span className="text-2xs shrink-0" style={{ color: colour }}>
          {humanize(task.status)}
          {task.retry_count > 0 && ` ·${task.retry_count}↻`}
        </span>
      </div>
      <div className="text-2xs text-fg-muted truncate mt-0.5" title={task.title}>{task.title}</div>
      <div className="text-2xs text-fg-faint truncate mt-0.5">{task.assigned_agent ? humanize(task.assigned_agent) : "unassigned"}</div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { task: TaskNode };

function Dag({ graph, selectedKey, onSelect }: { graph: TaskGraph; selectedKey: string | null; onSelect: (key: string) => void }) {
  const { nodes, edges } = useMemo(() => {
    const positions = layoutDag(graph.tasks.map((t) => t.key), graph.edges, NODE);
    const byKey = new Map(graph.tasks.map((t) => [t.key, t]));
    const nodes: Node<TaskNodeData>[] = graph.tasks.map((task) => ({
      id: task.key,
      type: "task",
      position: positions.get(task.key) ?? { x: 0, y: 0 },
      data: { task, selected: task.key === selectedKey },
      draggable: false,
      connectable: false,
    }));
    const edges: Edge[] = graph.edges
      .filter((e) => byKey.has(e.source) && byKey.has(e.target))
      .map((e) => {
        const target = byKey.get(e.target)!;
        const active = target.status === "running" || target.status === "retrying";
        const done = byKey.get(e.source)!.status === "succeeded";
        return { id: `${e.source}->${e.target}`, source: e.source, target: e.target, animated: active, style: { stroke: active ? "#5b9cf5" : done ? "#3f5a4c" : "#3a4452", strokeWidth: 1.25 } };
      });
    return { nodes, edges };
  }, [graph, selectedKey]);
  // Open on the tasks that are executing (or the whole graph), never so small that labels are unreadable.
  const [focus] = useState(() => graph.tasks.filter((t) => t.status === "running" || t.status === "retrying" || t.status === "blocked").map((t) => ({ id: t.key })));
  return (
    <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.08, minZoom: 0.5, maxZoom: 1, nodes: focus.length ? focus : undefined }} minZoom={0.15} maxZoom={1.6} nodesConnectable={false} onNodeClick={(_, node) => onSelect(node.id)}>
      <Background color="#1c222a" gap={24} />
      <Controls showInteractive={false} />
      <MiniMap pannable zoomable nodeColor={(node) => STATUS_HEX[(node.data as TaskNodeData).task.status] ?? "#6b7584"} maskColor="rgba(10,12,15,0.7)" style={{ width: 150, height: 90 }} />
    </ReactFlow>
  );
}

// ------------------------------------------------------------------ task drawer

function scoreRows(scores: Record<string, number | LinUcbScore>): { agent: string; value: number; detail: string }[] {
  return Object.entries(scores)
    .map(([agent, score]) =>
      typeof score === "number"
        ? { agent, value: score, detail: "smoothed reward + fit" }
        : { agent, value: score.ucb, detail: `mean ${fmtMetric(score.mean, 3)} + bonus ${fmtMetric(score.bonus, 3)}` },
    )
    .sort((a, b) => b.value - a.value);
}

function TaskDrawer({ task, onClose, events }: { task: Task | null; onClose: () => void; events: RunEvent[] }) {
  if (!task) return null;
  const r = task.routing ?? {};
  const history = events.filter((e) => (e.type === "task.status" && e.payload.key === task.key) || (e.type === "agent.message" && e.payload.task === task.key));
  const checks = Object.entries(task.evaluation?.checks ?? {});
  return (
    <Drawer open title={task.title} subtitle={<span className="font-mono">{task.key} · {humanize(task.category)}</span>} onClose={onClose}>
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={task.status} />
        {task.retry_count > 0 && <Badge tone="warn">Retry {task.retry_count} of {task.max_retries}</Badge>}
        <Badge>priority {task.priority}</Badge>
        <Badge>complexity {task.complexity.toFixed(2)}</Badge>
      </div>
      {task.error && <Notice tone="bad" title="Error"><span className="font-mono break-words whitespace-pre-wrap">{task.error}</span></Notice>}
      {task.status === "blocked" && <Notice tone="warn" title="Blocked">This task is waiting, typically for an approval. See pending approvals on this page.</Notice>}
      {task.description && <p className="text-xs text-fg-muted leading-relaxed">{task.description}</p>}

      <DrawerSection title="Execution">
        <KeyValue
          items={[
            ["Assigned agent", task.assigned_agent ? humanize(task.assigned_agent) : "unassigned"],
            ["Created by", task.created_by],
            ["Depends on", task.depends_on.length ? <span className="font-mono">{task.depends_on.join(", ")}</span> : "nothing"],
            ["Contract", <span className="font-mono">{task.input_schema} → {task.output_schema}</span>],
            ["Started", fmtDateTime(task.started_at)],
            ["Finished", fmtDateTime(task.finished_at)],
            ["Duration", fmtDuration(secondsBetween(task.started_at, task.finished_at))],
            ["Retries", `${task.retry_count} of ${task.max_retries}`],
            ["Timeout", `${task.timeout_s} s`],
          ]}
        />
      </DrawerSection>

      <DrawerSection title="Routing decision">
        {Object.keys(r).length === 0 ? (
          <p className="text-xs text-fg-faint">Not routed yet.</p>
        ) : (
          <div className="space-y-2.5">
            <KeyValue
              items={[
                ["Strategy", <Badge tone="accent">{r.strategy ?? "—"}</Badge>],
                ["Chosen agent", r.agent ? humanize(r.agent) : "—"],
                ["Attempt", r.attempt ?? "—"],
                ["Candidates", r.candidates?.length ? r.candidates.map(humanize).join(", ") : "—"],
                ...(r.reason ? ([["Reason", r.reason]] as [string, string][]) : []),
                ...(r.cold_start ? ([["Cold start", r.cold_start]] as [string, string][]) : []),
                ...(r.policy_version !== undefined ? ([["Policy version", `v${r.policy_version}`]] as [string, string][]) : []),
                ...(r.observed !== undefined ? ([["Verified outcomes used", String(r.observed)]] as [string, string][]) : []),
              ]}
            />
            {r.scores && Object.keys(r.scores).length > 0 && (
              <table className="w-full text-xs">
                <thead>
                  <tr><th className="th">Candidate</th><th className="th text-right">{r.strategy === "linucb" ? "UCB score" : "Score"}</th><th className="th">Composition</th></tr>
                </thead>
                <tbody>
                  {scoreRows(r.scores).map((row) => (
                    <tr key={row.agent}>
                      <td className="td">{humanize(row.agent)} {row.agent === r.agent && <Badge tone="accent">chosen</Badge>}</td>
                      <td className="td num text-right">{fmtMetric(row.value, 3)}</td>
                      <td className="td text-fg-muted">{row.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </DrawerSection>

      <DrawerSection title="Acceptance">
        {task.acceptance_criteria.length > 0 && (
          <ul className="list-disc pl-4 text-xs text-fg-muted space-y-0.5 mb-2.5">
            {task.acceptance_criteria.map((criterion) => <li key={criterion}>{criterion}</li>)}
          </ul>
        )}
        {task.evaluation ? (
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs">
              <Badge tone={task.evaluation.passed ? "ok" : "bad"}>{task.evaluation.passed ? "Passed" : "Not passed"}</Badge>
              {typeof task.evaluation.score === "number" && <span className="text-fg-muted">score <span className="num text-fg">{task.evaluation.score.toFixed(3)}</span></span>}
            </div>
            {checks.length > 0 && (
              <ul className="grid sm:grid-cols-2 gap-1 text-xs">
                {checks.map(([name, ok]) => (
                  <li key={name} className="flex items-center gap-2">
                    <span className={cx("h-1.5 w-1.5 rounded-full", ok ? "bg-ok" : "bg-bad")} />
                    <span className="text-fg-muted">{humanize(name)}</span>
                    <span className={ok ? "text-ok" : "text-bad"}>{ok ? "pass" : "fail"}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <p className="text-xs text-fg-faint">Not evaluated yet.</p>
        )}
      </DrawerSection>

      <DrawerSection title={`Execution history (${history.length})`}>
        {history.length === 0 ? (
          <p className="text-xs text-fg-faint">No events recorded for this task.</p>
        ) : (
          <ol className="space-y-1 text-xs">
            {history.map((e) => (
              <li key={e.id} className="flex gap-3">
                <span className="num text-fg-faint shrink-0">{fmtTime(e.created_at)}</span>
                <span className="text-fg-muted break-words">{describeEvent(e)}</span>
              </li>
            ))}
          </ol>
        )}
      </DrawerSection>

      <DrawerSection title="Input"><JsonView value={Object.keys(task.input).length ? task.input : null} maxHeight={200} /></DrawerSection>
      <DrawerSection title={`Result (${task.output_schema})`}><JsonView value={task.result} maxHeight={420} /></DrawerSection>
    </Drawer>
  );
}

// ------------------------------------------------------------------ approvals

function Approvals({ approvals, runId }: { approvals: Approval[]; runId: string }) {
  const queryClient = useQueryClient();
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) => api.decideApproval(id, approve),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["run", runId] }),
  });
  if (approvals.length === 0) return <Empty title="No approval requests">Actions that need explicit authorisation appear here with approve and deny controls.</Empty>;
  return (
    <ul className="divide-y divide-ink-800">
      {approvals.map((a) => (
        <li key={a.id} className="px-4 py-3 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-fg">{a.action}</span>
            <StatusBadge status={a.status} pulse={a.status === "pending"} />
            <span className="num text-fg-faint">{fmtDateTime(a.created_at)}</span>
            {a.decided_by && <span className="text-fg-faint">by {a.decided_by}</span>}
            {a.status === "pending" && (
              <span className="ml-auto flex items-center gap-1.5">
                {decide.isPending && decide.variables?.id === a.id && <Spinner />}
                <button className="btn btn-primary" disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, approve: true })}>Approve</button>
                <button className="btn btn-danger" disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, approve: false })}>Deny</button>
              </span>
            )}
          </div>
          <p className="text-fg-muted mt-1.5">{a.reason}</p>
          {Object.keys(a.payload ?? {}).length > 0 && <div className="mt-2"><JsonView value={a.payload} maxHeight={140} /></div>}
        </li>
      ))}
      {decide.isError && <li className="px-4 py-2"><InlineError error={decide.error} /></li>}
    </ul>
  );
}

// ------------------------------------------------------------------ timeline

const TONE_DOT: Record<string, string> = { ok: "bg-ok", bad: "bg-bad", warn: "bg-warn", accent: "bg-accent", neutral: "bg-ink-600" };

function Timeline({ events, state }: { events: RunEvent[]; state: string }) {
  const [type, setType] = useState("all");
  const [limit, setLimit] = useState(200);
  const types = useMemo(() => Array.from(new Set(events.map((e) => e.type))).sort(), [events]);
  const filtered = useMemo(() => (type === "all" ? events : events.filter((e) => e.type === type)), [events, type]);
  const shown = filtered.slice(-limit).reverse();
  if (events.length === 0) {
    return state === "connecting" ? <div className="py-8 flex justify-center text-xs text-fg-muted gap-2"><Spinner /> Loading event history…</div> : <Empty title="No events recorded">Events appear here as the workflow executes.</Empty>;
  }
  return (
    <div>
      <div className="flex items-center justify-between gap-3 px-4 py-2 border-b border-ink-800">
        <span className="text-2xs text-fg-muted">Newest first · showing {shown.length} of {filtered.length}</span>
        <select className="input !w-auto !py-1 text-xs" value={type} onChange={(e) => setType(e.target.value)} aria-label="Filter by event type">
          <option value="all">All event types ({events.length})</option>
          {types.map((t) => <option key={t} value={t}>{t} ({events.filter((e) => e.type === t).length})</option>)}
        </select>
      </div>
      <ol className="max-h-[460px] overflow-y-auto">
        {shown.map((e) => (
          <li key={e.id} className="px-4 py-1.5 grid grid-cols-[64px_10px_150px_minmax(0,1fr)] gap-2.5 items-baseline text-xs border-b border-ink-800/60">
            <span className="num text-fg-faint">{fmtTime(e.created_at)}</span>
            <span className={cx("h-1.5 w-1.5 rounded-full self-center", TONE_DOT[eventTone(e)])} />
            <span className="font-mono text-2xs text-fg-muted truncate">{e.type}</span>
            <span className="text-fg-muted break-words">{describeEvent(e)}</span>
          </li>
        ))}
      </ol>
      {filtered.length > limit && (
        <div className="px-4 py-2"><button className="text-2xs text-accent hover:underline" onClick={() => setLimit((n) => n + 400)}>Show older events</button></div>
      )}
    </div>
  );
}

function AuditLog({ runId, live }: { runId: string; live: boolean }) {
  const audit = useAudit(runId, live);
  return (
    <Query query={audit} loadingLabel="Loading audit log">
      {(rows) =>
        rows.length === 0 ? (
          <Empty title="Audit log is empty">Tool calls and control actions are recorded here.</Empty>
        ) : (
          <div className="max-h-[500px] overflow-auto">
            <table className="w-full text-xs">
              <thead><tr><th className="th">Time</th><th className="th">Actor</th><th className="th">Action</th><th className="th">Decision</th><th className="th">Detail</th></tr></thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={index}>
                    <td className="td num text-fg-faint whitespace-nowrap">{fmtTime(row.created_at)}</td>
                    <td className="td">{humanize(row.actor)}</td>
                    <td className="td font-mono">{row.action}</td>
                    <td className="td"><Badge tone={row.allowed ? "ok" : "bad"}>{row.allowed ? "allowed" : "denied"}</Badge></td>
                    <td className="td font-mono text-2xs text-fg-muted break-all">{row.detail && Object.keys(row.detail).length ? JSON.stringify(row.detail) : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      }
    </Query>
  );
}

// ------------------------------------------------------------------ page body

function Body({ runId, run, graph }: { runId: string; run: Run | undefined; graph: TaskGraph }) {
  const { stream, live } = useRunContext();
  const approvals = useApprovals(runId, live);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [tab, setTab] = useState<"events" | "approvals" | "audit">("events");
  const selected = graph.tasks.find((t) => t.key === selectedKey) ?? null;
  const counts = useMemo(() => {
    const out: Record<string, number> = {};
    for (const task of graph.tasks) out[task.status] = (out[task.status] ?? 0) + 1;
    return out;
  }, [graph.tasks]);
  const attention = graph.tasks.filter((t) => t.status === "blocked" || t.status === "failed" || t.status === "retrying" || (t.retry_count > 0 && t.status !== "succeeded"));
  const retried = graph.tasks.filter((t) => t.retry_count > 0 && t.status === "succeeded");
  const pending = (approvals.data ?? []).filter((a) => a.status === "pending");

  return (
    <div className="space-y-5">
      {pending.length > 0 && (
        <Notice tone="warn" title={`${pending.length} approval${pending.length === 1 ? "" : "s"} pending`}>
          The workflow is waiting for an operator decision.{" "}
          <button className="text-accent hover:underline" onClick={() => setTab("approvals")}>Review approvals</button>
        </Notice>
      )}

      <Card
        title="Task graph"
        bodyClass="p-0"
        actions={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-fg-muted">
            {STATUS_ORDER.filter((s) => counts[s]).map((s) => (
              <span key={s} className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm" style={{ background: STATUS_HEX[s] }} />{humanize(s)} <span className="text-fg num">{counts[s]}</span></span>
            ))}
            <span title="Workflow state snapshots written between task batches">{graph.checkpoints} checkpoints</span>
            <span className="text-fg-faint hidden lg:inline">Drag to pan · scroll to zoom</span>
          </span>
        }
      >
        {graph.tasks.length === 0 ? (
          <Empty title="No tasks planned yet">{run && (run.status === "running" || run.status === "pending") ? "The planner is building the task graph. It appears here as soon as the first tasks are created." : "This run did not create any tasks."}</Empty>
        ) : (
          <div style={{ height: 560 }}><Dag graph={graph} selectedKey={selectedKey} onSelect={setSelectedKey} /></div>
        )}
      </Card>

      {(attention.length > 0 || retried.length > 0) && (
        <Card title="Needs attention" bodyClass="p-0">
          <table className="w-full text-xs">
            <thead><tr><th className="th">Task</th><th className="th">Status</th><th className="th">Agent</th><th className="th">Retries</th><th className="th">Error</th></tr></thead>
            <tbody>
              {[...attention, ...retried].map((task) => (
                <tr key={task.key} className="hover:bg-ink-850 cursor-pointer" onClick={() => setSelectedKey(task.key)}>
                  <td className="td"><span className="font-mono text-fg">{task.key}</span><span className="block text-2xs text-fg-muted">{task.title}</span></td>
                  <td className="td"><StatusBadge status={task.status} />{task.status === "succeeded" && <span className="block text-2xs text-fg-faint mt-0.5">recovered after retry</span>}</td>
                  <td className="td">{task.assigned_agent ? humanize(task.assigned_agent) : "—"}</td>
                  <td className="td num">{task.retry_count} / {task.max_retries}</td>
                  <td className="td text-bad max-w-md break-words">{task.error ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <Card bodyClass="p-0" title="Execution record">
        <div className="px-2">
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { key: "events", label: "Event timeline", count: stream.events.length },
              { key: "approvals", label: "Approvals", count: approvals.data?.length },
              { key: "audit", label: "Audit log" },
            ]}
          />
        </div>
        {tab === "events" && <Timeline events={stream.events} state={stream.state} />}
        {tab === "approvals" && <Query query={approvals} loadingLabel="Loading approvals">{(rows) => <Approvals approvals={rows} runId={runId} />}</Query>}
        {tab === "audit" && <AuditLog runId={runId} live={live} />}
      </Card>

      <TaskDrawer task={selected} onClose={() => setSelectedKey(null)} events={stream.events} />
    </div>
  );
}

function WorkflowBody({ runId, run }: { runId: string; run: Run | undefined }) {
  const { live } = useRunContext();
  const tasks = useTasks(runId, live);
  return <Query query={tasks} loadingLabel="Loading task graph">{(graph) => <Body key={runId} runId={runId} run={run} graph={graph} />}</Query>;
}

export default function WorkflowPage() {
  return (
    <>
      <PageHeader title="Live workflow" subtitle="The task dependency graph of the selected run, updated from the server event stream. Select a task for its routing decision, acceptance checks and result." />
      <RunScope>{(runId, run) => <WorkflowBody runId={runId} run={run} />}</RunScope>
    </>
  );
}
