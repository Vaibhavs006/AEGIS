import type { Data } from "plotly.js";
import { JsonView } from "../components/JsonView";
import { Plot } from "../components/Plot";
import { Badge, Card, Empty, KeyValue, Notice, PageHeader, Query, Stat } from "../components/ui";
import { useReliability, useRouting, useSystem } from "../hooks/queries";
import { fmtCost, fmtDateTime, fmtDuration, fmtMetric, fmtMs, fmtNumber, fmtPercent, humanize } from "../services/format";
import type { AgentReliability, RoutingState, SystemInfo } from "../types/api";

function Routing({ data }: { data: RoutingState }) {
  const policy = data.policy;
  const pulls = policy && policy.pulls && typeof policy.pulls === "object" ? Object.entries(policy.pulls as Record<string, number>).sort((a, b) => b[1] - a[1]) : [];
  const params = (policy?.params ?? {}) as Record<string, unknown>;
  const trace: Data = { type: "bar", orientation: "h", y: pulls.map(([name]) => humanize(name)).reverse(), x: pulls.map(([, n]) => n).reverse(), marker: { color: "#5b9cf5" }, hovertemplate: "%{y}: %{x} updates<extra></extra>" };
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Active policy" value={policy ? `v${policy.version}` : "—"} hint={policy ? `${policy.name} · ${policy.algorithm}` : "No learned policy stored yet"} />
        <Stat label="Policy updates" value={fmtNumber(policy?.n_updates)} hint="Verified task outcomes folded into the bandit" />
        <Stat label="Feedback groups" value={fmtNumber(data.feedback.length)} hint={`${fmtNumber(data.feedback.reduce((a, f) => a + f.n, 0))} verified outcomes`} />
        <Stat label="Cold-start threshold" value={data.cold_start_threshold} hint="Verified outcomes per category before LinUCB replaces the heuristic" />
      </div>
      {!policy && <Notice title="No learned routing policy yet">The policy is created when the first workflow finishes and its verified outcomes are recorded. Until then every routing decision is static or heuristic.</Notice>}
      <div className="grid xl:grid-cols-2 gap-5">
        <Card title="Reward definition">
          <p className="font-mono text-xs text-fg bg-ink-850 border border-ink-700 rounded px-3 py-2 break-words">{data.reward.formula}</p>
          <div className="mt-3"><KeyValue columns={2} items={Object.entries(data.reward.weights).map(([k, w]) => [`w_${k}`, <span className="num">{w}</span>])} /></div>
          {policy && (
            <div className="mt-4">
              <div className="label mb-1.5">Policy parameters</div>
              <KeyValue columns={2} items={Object.entries(params).filter(([, v]) => typeof v !== "object").map(([k, v]) => [k, <span className="num">{String(v)}</span>])} />
            </div>
          )}
          <div className="mt-4">
            <div className="label mb-1.5">Context features ({data.feature_names.length})</div>
            <div className="flex flex-wrap gap-1">{data.feature_names.map((f) => <Badge key={f}><span className="font-mono">{f}</span></Badge>)}</div>
          </div>
        </Card>
        <Card title="Bandit updates per agent (arm)">
          {pulls.length ? <Plot data={[trace]} layout={{ showlegend: false, xaxis: { title: { text: "updates" }, dtick: 1 }, margin: { l: 190 } }} height={Math.max(220, pulls.length * 26 + 70)} /> : <Empty title="No arms updated yet" />}
        </Card>
      </div>
      <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-5 items-start">
        <Card title="Verified feedback by category and agent" bodyClass="p-0">
          {data.feedback.length === 0 ? <Empty title="No routing feedback">Feedback is written when a workflow is finalised and each task outcome has been verified.</Empty> : (
            <div className="overflow-auto max-h-[460px]">
              <table className="w-full text-xs">
                <thead><tr><th className="th">Task category</th><th className="th">Agent</th><th className="th">Strategy used</th><th className="th text-right">Outcomes</th><th className="th text-right">Mean reward</th></tr></thead>
                <tbody>
                  {data.feedback.map((f, i) => (
                    <tr key={i}>
                      <td className="td">{humanize(f.category)}</td><td className="td">{humanize(f.agent)}</td><td className="td"><Badge>{f.strategy}</Badge></td>
                      <td className="td num text-right">{f.n}{f.n < data.cold_start_threshold && <span className="text-fg-faint" title="Below the cold-start threshold"> *</span>}</td>
                      <td className="td num text-right">{fmtMetric(f.mean_reward, 3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="text-2xs text-fg-faint px-3 py-2">* fewer outcomes than the cold-start threshold ({data.cold_start_threshold}); means over so few outcomes are unstable.</p>
            </div>
          )}
        </Card>
        <Card title="Policy versions" bodyClass="p-0">
          {data.versions.length === 0 ? <Empty title="No versions stored" /> : (
            <table className="w-full text-xs">
              <thead><tr><th className="th">Version</th><th className="th text-right">Updates</th><th className="th">Created</th><th className="th">State</th></tr></thead>
              <tbody>{data.versions.map((v) => <tr key={v.version}><td className="td num">v{v.version}</td><td className="td num text-right">{v.n_updates}</td><td className="td num text-fg-muted">{fmtDateTime(v.created_at)}</td><td className="td">{v.is_active ? <Badge tone="ok">active</Badge> : <Badge>superseded</Badge>}</td></tr>)}</tbody>
            </table>
          )}
        </Card>
      </div>
    </div>
  );
}

function Reliability({ rows }: { rows: AgentReliability[] }) {
  if (!rows.length) return <Empty title="No agent executions recorded">Reliability statistics are computed from stored agent executions across all runs.</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr>
            <th className="th">Agent definition</th><th className="th">Calibration</th><th className="th text-right">Executions</th><th className="th text-right">Completion</th><th className="th text-right">Validation errors</th>
            <th className="th text-right">Reviewer rejections</th><th className="th text-right">Mean quality</th><th className="th text-right">Mean reward</th><th className="th text-right">Mean / p95 latency</th>
            <th className="th text-right">Sandbox</th><th className="th text-right">Cost</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.agent} className="hover:bg-ink-850">
              <td className="td text-fg whitespace-nowrap">{humanize(r.agent)}<span className="block text-2xs text-fg-faint">{r.verified_outcomes} verified outcomes</span></td>
              <td className="td">
                {r.calibration.available ? (
                  <span className="num text-fg-muted whitespace-nowrap" title={`n=${r.calibration.n} · mean confidence ${fmtMetric(r.calibration.mean_confidence, 3)} · accuracy ${fmtMetric(r.calibration.accuracy, 3)}`}>Brier {fmtMetric(r.calibration.brier, 3)} · ECE {fmtMetric(r.calibration.ece, 3)}</span>
                ) : (
                  <Badge tone="warn" title={r.calibration.reason}>insufficient samples (n={r.calibration.n})</Badge>
                )}
              </td>
              <td className="td num text-right">{r.executions}</td>
              <td className="td num text-right">{fmtPercent(r.completion_rate)}</td>
              <td className="td num text-right">{fmtPercent(r.validation_error_rate)}</td>
              <td className="td num text-right">{fmtPercent(r.reviewer_rejection_rate)}</td>
              <td className="td num text-right">{fmtMetric(r.mean_quality, 3)}</td>
              <td className="td num text-right">{fmtMetric(r.mean_reward, 3)}</td>
              <td className="td num text-right whitespace-nowrap">{fmtMs(r.mean_latency_ms)} / {fmtMs(r.p95_latency_ms)}</td>
              <td className="td num text-right">{fmtDuration(r.sandbox_seconds)}</td>
              <td className="td num text-right">{fmtCost(r.total_cost_usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-2xs text-fg-faint px-3 py-2">A dash means the statistic has no observations yet. Calibration is reported only when enough labelled outcomes exist{rows.find((r) => !r.calibration.available)?.calibration.reason ? ` (${rows.find((r) => !r.calibration.available)!.calibration.reason})` : ""}.</p>
    </div>
  );
}

function Registry({ system }: { system: SystemInfo }) {
  return (
    <div className="grid xl:grid-cols-2 gap-5 items-start">
      <Card title={`Tool registry (${system.tools.length})`} bodyClass="p-0">
        <ul className="divide-y divide-ink-800 max-h-[480px] overflow-y-auto">
          {system.tools.map((tool) => (
            <li key={tool.name} className="px-4 py-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-2"><span className="font-mono text-fg">{tool.name}</span>{tool.requires_approval && <Badge tone="warn">requires approval</Badge>}{tool.external && <Badge tone="violet">external</Badge>}</div>
              <p className="text-fg-muted mt-0.5">{tool.description}</p>
            </li>
          ))}
        </ul>
      </Card>
      <Card title={`Specialist templates (${system.specialist_templates.length})`} bodyClass="p-0">
        <ul className="divide-y divide-ink-800 max-h-[480px] overflow-y-auto">
          {system.specialist_templates.map((t) => (
            <li key={t.template} className="px-4 py-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-2"><span className="text-fg font-medium">{t.role}</span><span className="font-mono text-2xs text-fg-faint">{t.template}</span></div>
              <p className="text-fg-muted mt-0.5">{t.objective}</p>
              <div className="flex flex-wrap gap-1 mt-1.5">{t.capabilities.map((c) => <Badge key={c}>{c}</Badge>)}{t.tools.map((x) => <Badge key={x} tone="accent">{x}</Badge>)}</div>
              {Object.keys(t.parameters).length > 0 && <div className="mt-1.5"><JsonView value={t.parameters} maxHeight={90} /></div>}
            </li>
          ))}
        </ul>
      </Card>
      <Card title="Model tiers and limits" className="xl:col-span-2">
        <div className="grid md:grid-cols-2 gap-x-8 gap-y-4">
          <div>
            <div className="label mb-1.5">Model per tier {system.llm_provider === "mock" && <Badge tone="warn" className="ml-1.5 normal-case">not called: provider is mock</Badge>}</div>
            <KeyValue items={Object.entries(system.models).map(([tier, model]) => [humanize(tier), <span className="font-mono">{model}</span>])} />
          </div>
          <div>
            <div className="label mb-1.5">Workflow limits</div>
            <KeyValue items={Object.entries(system.limits).map(([k, v]) => [humanize(k), <span className="num">{fmtNumber(v)}</span>])} />
          </div>
        </div>
      </Card>
    </div>
  );
}

export default function IntelligencePage() {
  const routing = useRouting();
  const reliability = useReliability();
  const system = useSystem();
  return (
    <>
      <PageHeader title="Intelligence" subtitle="What the platform has learned about itself: the routing policy and its verified feedback, empirical agent reliability, and the tools and specialist templates agents can use." />
      <div className="space-y-5">
        <h2 className="label">Routing policy</h2>
        <Query query={routing} loadingLabel="Loading routing policy">{(data) => <Routing data={data} />}</Query>
        <h2 className="label pt-2">Agent reliability</h2>
        <Card bodyClass="p-0"><Query query={reliability} loadingLabel="Loading reliability">{(rows) => <Reliability rows={rows} />}</Query></Card>
        <h2 className="label pt-2">Capabilities</h2>
        <Query query={system} loadingLabel="Loading registry">{(data) => <Registry system={data} />}</Query>
      </div>
    </>
  );
}
