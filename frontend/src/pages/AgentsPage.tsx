import { useMemo, useState } from "react";
import { Background, Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { JsonView } from "../components/JsonView";
import { RunScope } from "../components/RunScope";
import { Badge, Card, Empty, KeyValue, PageHeader, Query, SimulatedBadge, StatusBadge, cx } from "../components/ui";
import { MESSAGE_LABEL, describeMessage, messageTone } from "../features/describe";
import { useAgents } from "../hooks/queries";
import { useRunContext } from "../features/RunContext";
import { fmtCompact, fmtCost, fmtDuration, fmtMs, fmtNumber, fmtTime, humanize } from "../services/format";
import { layoutTree } from "../services/layout";
import type { Agent, AgentMessage, AgentsOut, Run } from "../types/api";

const NODE = { nodeWidth: 250, nodeHeight: 84, gapX: 110, gapY: 14 };

type AgentNodeData = { agent: Agent; selected: boolean };

function AgentNode({ data }: NodeProps<Node<AgentNodeData>>) {
  const { agent, selected } = data;
  const root = agent.depth === 0;
  return (
    <div
      className={cx(
        "rounded-md px-3 py-2 bg-ink-850 text-left border",
        agent.is_dynamic ? "border-dashed border-violet/70" : root ? "border-accent/70" : "border-ink-600",
        selected && "ring-2 ring-accent",
        agent.status === "retired" && "opacity-60",
      )}
      style={{ width: NODE.nodeWidth, height: NODE.nodeHeight }}
    >
      <Handle type="target" position={Position.Left} />
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold text-fg truncate">{humanize(agent.name)}</span>
        <StatusBadge status={agent.status} />
      </div>
      <div className="text-2xs text-fg-muted truncate mt-0.5">{agent.role}</div>
      <div className="text-2xs mt-1.5 truncate">
        {agent.current_task ? (
          <span className="text-accent-strong">Working on <span className="font-mono">{agent.current_task}</span></span>
        ) : agent.is_dynamic ? (
          <span className="text-violet" title={agent.spawn_reason ?? undefined}>Specialist · {agent.spawn_reason ?? "spawned on demand"}</span>
        ) : (
          <span className="text-fg-faint">{root ? "Root orchestrator" : "Core agent"} · {agent.tasks.length} task{agent.tasks.length === 1 ? "" : "s"}</span>
        )}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { agent: AgentNode };

function Hierarchy({ agents, selectedId, onSelect }: { agents: Agent[]; selectedId: string | null; onSelect: (id: string) => void }) {
  const { nodes, edges } = useMemo(() => {
    // Core agents first, then specialists, so the two groups read as separate bands.
    const ordered = [...agents].sort((a, b) => Number(a.is_dynamic) - Number(b.is_dynamic));
    const positions = layoutTree(ordered.map((a) => ({ id: a.id, parentId: a.parent_id })), NODE);
    const ids = new Set(agents.map((a) => a.id));
    const nodes: Node<AgentNodeData>[] = ordered.map((agent) => ({
      id: agent.id,
      type: "agent",
      position: positions.get(agent.id) ?? { x: 0, y: 0 },
      data: { agent, selected: agent.id === selectedId },
      draggable: false,
      connectable: false,
    }));
    const edges: Edge[] = agents
      .filter((a) => a.parent_id && ids.has(a.parent_id))
      .map((a) => ({
        id: `${a.parent_id}-${a.id}`,
        source: a.parent_id!,
        target: a.id,
        animated: a.status === "busy",
        style: { stroke: a.status === "busy" ? "#5b9cf5" : a.is_dynamic ? "#6d5fa8" : "#3a4452", strokeDasharray: a.is_dynamic ? "5 4" : undefined },
      }));
    return { nodes, edges };
  }, [agents, selectedId]);
  return (
    <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.12 }} minZoom={0.25} maxZoom={1.5} nodesConnectable={false} onNodeClick={(_, node) => onSelect(node.id)} proOptions={{ hideAttribution: false }}>
      <Background color="#1c222a" gap={24} />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}

function AgentDetail({ agent, run }: { agent: Agent; run: Run | undefined }) {
  const s = agent.stats;
  const estimated = run?.config.provider === "mock";
  return (
    <div className="space-y-4 text-xs">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-fg">{humanize(agent.name)}</h3>
          <StatusBadge status={agent.status} />
          {agent.is_dynamic ? <Badge tone="violet">Dynamic specialist</Badge> : <Badge>{agent.depth === 0 ? "Root" : "Core agent"}</Badge>}
        </div>
        <p className="text-fg-muted mt-0.5">{agent.role}</p>
        <p className="text-fg mt-2 leading-relaxed">{agent.objective}</p>
        {agent.spawn_reason && (
          <p className="mt-2 rounded border border-violet/30 bg-violet/5 px-2.5 py-1.5 text-fg-muted">
            <span className="text-violet font-medium">Spawn reason:</span> {agent.spawn_reason}
          </p>
        )}
      </div>

      <KeyValue
        items={[
          ["Current task", agent.current_task ? <span className="font-mono text-accent-strong">{agent.current_task}</span> : <span className="text-fg-faint">none</span>],
          ["Model tier", <span className="inline-flex items-center gap-1.5">{agent.model_tier}{estimated && <SimulatedBadge label="Mock LLM" title="Rule-based reasoning; no model of this tier was called" />}</span>],
          ["Delegation depth", agent.depth],
          ["Evaluation criterion", agent.evaluation_criterion],
        ]}
      />

      <div>
        <div className="label mb-1.5">Execution statistics</div>
        <div className="grid grid-cols-3 gap-2">
          {[
            ["Executions", fmtNumber(s.executions)],
            ["Succeeded", fmtNumber(s.succeeded)],
            ["Failed", fmtNumber(s.failed)],
            ["LLM calls", fmtNumber(s.llm_calls)],
            [estimated ? "Tokens (est.)" : "Tokens", fmtCompact(s.tokens)],
            ["Tool calls", fmtNumber(s.tool_calls)],
            ["Sandbox time", fmtDuration(s.sandbox_seconds)],
            ["Mean latency", fmtMs(s.mean_latency_ms)],
            ["Cost", fmtCost(s.cost_usd)],
          ].map(([label, value]) => (
            <div key={label} className="rounded border border-ink-700 bg-ink-850 px-2.5 py-1.5">
              <div className="text-2xs text-fg-faint">{label}</div>
              <div className={cx("num text-sm", label === "Failed" && s.failed > 0 ? "text-bad" : "text-fg")}>{value}</div>
            </div>
          ))}
        </div>
      </div>

      <div>
        <div className="label mb-1.5">Delegated tasks ({agent.tasks.length})</div>
        {agent.tasks.length === 0 ? (
          <p className="text-fg-faint">No tasks assigned yet.</p>
        ) : (
          <ul className="space-y-1">
            {agent.tasks.map((task) => (
              <li key={task.key} className="flex items-center justify-between gap-2 rounded border border-ink-800 px-2.5 py-1.5">
                <span className="min-w-0">
                  <span className="font-mono text-fg">{task.key}</span>
                  <span className="block text-2xs text-fg-muted truncate">{task.title}</span>
                </span>
                <StatusBadge status={task.status} />
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <div className="label mb-1.5">Capabilities</div>
        <div className="flex flex-wrap gap-1">{agent.capabilities.map((c) => <Badge key={c}>{c}</Badge>)}</div>
      </div>
      <div>
        <div className="label mb-1.5">Allowed tools</div>
        <div className="flex flex-wrap gap-1">
          {agent.allowed_tools.length ? agent.allowed_tools.map((t) => <Badge key={t} tone="accent">{t}</Badge>) : <span className="text-fg-faint">none</span>}
        </div>
      </div>
      {Object.keys(agent.parameters).length > 0 && (
        <div>
          <div className="label mb-1.5">Parameters</div>
          <JsonView value={agent.parameters} maxHeight={160} />
        </div>
      )}
      {Object.keys(agent.budget).length > 0 && (
        <div>
          <div className="label mb-1.5">Budget</div>
          <JsonView value={agent.budget} maxHeight={120} />
        </div>
      )}
    </div>
  );
}

function MessageFeed({ messages, focusAgent }: { messages: AgentMessage[]; focusAgent: string | null }) {
  const [type, setType] = useState<string>("all");
  const [onlyAgent, setOnlyAgent] = useState(false);
  const types = useMemo(() => Array.from(new Set(messages.map((m) => m.type))).sort(), [messages]);
  const shown = messages.filter((m) => (type === "all" || m.type === type) && (!onlyAgent || !focusAgent || m.sender === focusAgent || m.recipient === focusAgent));
  return (
    <Card
      title="Message feed"
      bodyClass="p-0"
      actions={
        <>
          {focusAgent && (
            <label className="flex items-center gap-1.5 text-2xs text-fg-muted cursor-pointer">
              <input type="checkbox" className="accent-[#5b9cf5]" checked={onlyAgent} onChange={(e) => setOnlyAgent(e.target.checked)} />
              Only {humanize(focusAgent).toLowerCase()}
            </label>
          )}
          <select className="input !w-auto !py-1 text-xs" value={type} onChange={(e) => setType(e.target.value)} aria-label="Filter by message type">
            <option value="all">All types ({messages.length})</option>
            {types.map((t) => (
              <option key={t} value={t}>{MESSAGE_LABEL[t] ?? humanize(t)} ({messages.filter((m) => m.type === t).length})</option>
            ))}
          </select>
        </>
      }
    >
      {shown.length === 0 ? (
        <Empty title="No messages">{messages.length ? "No message matches the current filter." : "Agents have not exchanged messages yet."}</Empty>
      ) : (
        <ul className="max-h-[440px] overflow-y-auto divide-y divide-ink-800">
          {shown.map((m) => (
            <li key={m.id} className="px-4 py-2 grid grid-cols-[64px_112px_minmax(0,1fr)] gap-3 items-baseline text-xs">
              <span className="num text-fg-faint">{fmtTime(m.created_at)}</span>
              <span><Badge tone={messageTone(m.type)}>{MESSAGE_LABEL[m.type] ?? humanize(m.type)}</Badge></span>
              <span className="min-w-0">
                <span className="text-fg">{humanize(m.sender)}</span>
                <span className="text-fg-faint"> → </span>
                <span className="text-fg">{humanize(m.recipient)}</span>
                {m.task && <span className="font-mono text-fg-muted"> · {m.task}</span>}
                <span className="block text-fg-muted break-words">{describeMessage(m)}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Organization({ data, run }: { data: AgentsOut; run: Run | undefined }) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const agents = data.agents;
  const selected = agents.find((a) => a.id === selectedId) ?? agents.find((a) => a.depth === 0) ?? agents[0];
  const dynamic = agents.filter((a) => a.is_dynamic).length;
  const busy = agents.filter((a) => a.status === "busy").length;
  if (agents.length === 0) {
    return (
      <div className="card">
        <Empty title="No agents instantiated yet">{run?.status === "pending" || run?.status === "running" ? "The Commander forms the team when the workflow starts. This view updates live." : "This run never formed a team."}</Empty>
      </div>
    );
  }
  return (
    <div className="space-y-5">
      <div className="grid xl:grid-cols-[minmax(0,1fr)_400px] gap-5 items-start">
        <Card
          title="Hierarchy"
          bodyClass="p-0"
          actions={
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-fg-muted">
              <span><span className="text-fg num">{agents.length}</span>{data.limits.max_agents ? ` / ${data.limits.max_agents}` : ""} agents</span>
              <span><span className="text-accent-strong num">{busy}</span> busy</span>
              <span className="inline-flex items-center gap-1"><span className="h-2.5 w-3.5 rounded-sm border border-ink-600" /> core</span>
              <span className="inline-flex items-center gap-1"><span className="h-2.5 w-3.5 rounded-sm border border-dashed border-violet" /> specialist ({dynamic})</span>
              {data.limits.max_delegation_depth !== undefined && <span>max depth {data.limits.max_delegation_depth}</span>}
            </span>
          }
        >
          <div style={{ height: Math.min(760, Math.max(420, agents.length * 62)) }}>
            <Hierarchy agents={agents} selectedId={selected?.id ?? null} onSelect={setSelectedId} />
          </div>
        </Card>
        <Card title="Agent detail" className="xl:max-h-[810px]" bodyClass="p-4 overflow-y-auto">
          {selected && <AgentDetail agent={selected} run={run} />}
        </Card>
      </div>
      <MessageFeed messages={data.messages} focusAgent={selected?.name ?? null} />
    </div>
  );
}

export default function AgentsPage() {
  const { live } = useRunContext();
  return (
    <>
      <PageHeader title="Agent organization" subtitle="The Commander, the core team and the specialists it spawned for this run, with their tasks, tools and typed messages." />
      <RunScope>{(runId, run) => <AgentsBody runId={runId} run={run} live={live} />}</RunScope>
    </>
  );
}

function AgentsBody({ runId, run, live }: { runId: string; run: Run | undefined; live: boolean }) {
  const agents = useAgents(runId, live);
  return <Query query={agents} loadingLabel="Loading agents">{(data) => <Organization key={runId} data={data} run={run} />}</Query>;
}
