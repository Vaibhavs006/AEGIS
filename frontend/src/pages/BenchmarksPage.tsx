import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { Data } from "plotly.js";
import { Plot } from "../components/Plot";
import { Badge, Card, Empty, InlineError, KeyValue, Notice, PageHeader, Query, SimulatedBadge, Spinner, Stat, StatusBadge, Tabs, cx } from "../components/ui";
import { useBenchmarkBatch, useBenchmarks } from "../hooks/queries";
import { api } from "../services/api";
import { fmtDateTime, fmtDuration, fmtSigned, humanize, parseSeeds } from "../services/format";
import type { BenchmarkBatch, BenchmarkBatchDetail, BenchmarkConfiguration, BenchmarkMetric, BenchmarksOut } from "../types/api";

type Tab = "results" | "tasks" | "suite" | "configurations";
const REFERENCE = "adaptive_aegis";

function digitsFor(key: string): number {
  return key === "tokens" || key === "latency_s" ? 1 : 3;
}

function StartBatch({ data }: { data: BenchmarksOut }) {
  const queryClient = useQueryClient();
  const [text, setText] = useState("0, 1, 2");
  const seeds = parseSeeds(text);
  const start = useMutation({
    mutationFn: () => api.startBenchmark({ seeds: seeds! }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["benchmarks"] }),
  });
  return (
    <Card title="Run a batch">
      {data.running ? (
        <div className="flex items-center gap-2.5 text-xs text-accent-strong" role="status"><Spinner /> A benchmark batch is running. Results appear here when it completes; this page refreshes automatically.</div>
      ) : (
        <div className="flex flex-wrap items-end gap-3">
          <label className="block">
            <span className="label">Seeds (1–10, comma separated)</span>
            <input className="input mt-1 num !w-48" value={text} onChange={(e) => setText(e.target.value)} aria-invalid={!seeds} />
          </label>
          <button className="btn btn-primary" disabled={!seeds || start.isPending} onClick={() => start.mutate()}>{start.isPending && <Spinner />} Start batch</button>
          <span className="text-2xs text-fg-faint max-w-md">Runs every configuration over the whole suite once per seed, in a background process with its own scratch databases. This takes several minutes.</span>
        </div>
      )}
      {!seeds && !data.running && <p className="text-2xs text-warn mt-1.5">Enter between 1 and 10 non-negative integers.</p>}
      {start.isSuccess && !data.running && <p className="text-2xs text-fg-muted mt-2">Batch started (pid {start.data.pid}, seeds {start.data.seeds.join(", ")}). Log: <span className="font-mono">{start.data.log}</span></p>}
      <InlineError error={start.error} />
      <p className="text-2xs text-fg-faint mt-3">Command line: <span className="font-mono text-fg-muted">{data.reproduce}</span></p>
    </Card>
  );
}

function ResultsTable({ batch, metrics, names, labels }: { batch: BenchmarkBatch; metrics: BenchmarkMetric[]; names: string[]; labels: Record<string, string> }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr>
            <th className="th sticky left-0 z-10">Metric</th>
            {names.map((n) => <th key={n} className={cx("th text-right", n === REFERENCE && "text-accent-strong")}>{labels[n] ?? n}</th>)}
          </tr>
        </thead>
        <tbody>
          {metrics.map((metric) => {
            const means = names.map((n) => batch.results[n]?.[metric.key]?.mean ?? null);
            const present = means.filter((v): v is number => v !== null);
            const best = present.length ? (metric.higher_is_better ? Math.max(...present) : Math.min(...present)) : null;
            const allEqual = present.length > 1 && present.every((v) => v === present[0]);
            return (
              <tr key={metric.key} className="hover:bg-ink-850">
                <td className="td sticky left-0 bg-ink-900 min-w-[190px]" title={metric.description}>
                  <span className="text-fg">{metric.label}</span>
                  <span className="block text-2xs text-fg-faint">{metric.higher_is_better ? "higher is better" : "lower is better"}</span>
                </td>
                {names.map((n, i) => {
                  const stat = batch.results[n]?.[metric.key];
                  const isBest = best !== null && !allEqual && means[i] === best;
                  return (
                    <td key={n} className={cx("td num text-right whitespace-nowrap", isBest ? "text-fg font-semibold" : "text-fg-muted")} title={stat ? `n=${stat.n} seeds` : undefined}>
                      {stat && stat.mean !== null ? (
                        <>
                          {stat.mean.toFixed(digitsFor(metric.key))}
                          <span className="block text-2xs font-normal text-fg-faint">{stat.low !== null && stat.high !== null ? `[${stat.low.toFixed(digitsFor(metric.key))}, ${stat.high.toFixed(digitsFor(metric.key))}]` : `n=${stat.n}, no interval`}</span>
                        </>
                      ) : <span className="text-fg-faint">n/a</span>}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function MetricChart({ batch, metrics, names, labels }: { batch: BenchmarkBatch; metrics: BenchmarkMetric[]; names: string[]; labels: Record<string, string> }) {
  const [key, setKey] = useState("correctness");
  const metric = metrics.find((m) => m.key === key) ?? metrics[0];
  if (!metric) return null;
  const stats = names.map((n) => batch.results[n]?.[metric.key]);
  const trace: Data = {
    type: "bar",
    x: names.map((n) => labels[n] ?? n),
    y: stats.map((s) => s?.mean ?? null),
    marker: { color: names.map((n) => (n === REFERENCE ? "#5b9cf5" : "#3d5f8f")) },
    error_y: { type: "data", symmetric: false, array: stats.map((s) => (s && s.mean !== null && s.high !== null ? s.high - s.mean : 0)), arrayminus: stats.map((s) => (s && s.mean !== null && s.low !== null ? s.mean - s.low : 0)), color: "#9aa4b2", thickness: 1.25, width: 4 },
    hovertemplate: "%{x}<br>%{y:.4f}<extra></extra>",
  };
  return (
    <Card title="Metric by configuration" actions={<select className="input !w-auto !py-1 text-xs" value={metric.key} onChange={(e) => setKey(e.target.value)} aria-label="Metric">{metrics.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}</select>}>
      <Plot data={[trace]} layout={{ showlegend: false, yaxis: { title: { text: metric.label }, rangemode: "tozero" }, xaxis: { tickangle: -25 }, margin: { b: 110 } }} height={340} />
      <p className="text-2xs text-fg-faint mt-1">{metric.description} Bars: mean over seeds; whiskers: 95% t-interval. {metric.higher_is_better ? "Higher is better." : "Lower is better."}</p>
    </Card>
  );
}

function CategoryTable({ batch, names, labels }: { batch: BenchmarkBatch; names: string[]; labels: Record<string, string> }) {
  const categories = Array.from(new Set(names.flatMap((n) => Object.keys(batch.by_category[n] ?? {})))).sort();
  if (!categories.length) return <Empty title="No category results" />;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead><tr><th className="th">Category</th>{names.map((n) => <th key={n} className="th text-right">{labels[n] ?? n}</th>)}</tr></thead>
        <tbody>
          {categories.map((category) => (
            <tr key={category}>
              <td className="td text-fg">{humanize(category)}</td>
              {names.map((n) => {
                const cell = batch.by_category[n]?.[category];
                return (
                  <td key={n} className="td num text-right" style={cell ? { background: `rgba(91,156,245,${(0.28 * cell.correctness).toFixed(3)})` } : undefined} title={cell ? `completion ${cell.completion_rate.toFixed(2)} · n=${cell.n}` : undefined}>
                    {cell ? cell.correctness.toFixed(2) : <span className="text-fg-faint">n/a</span>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-2xs text-fg-faint px-3 py-2">Mean grader score (correctness) per category over all seeds; hover a cell for completion rate and sample count. Shading is proportional to the score.</p>
    </div>
  );
}

function Comparisons({ batch, labels, metricLabels }: { batch: BenchmarkBatch; labels: Record<string, string>; metricLabels: Record<string, string> }) {
  if (!batch.comparisons.length) return <Empty title="No paired differences">Paired differences need the Adaptive AEGIS configuration and at least one other configuration in the batch.</Empty>;
  return (
    <div className="overflow-auto max-h-[520px]">
      <table className="w-full text-xs">
        <thead><tr><th className="th">D compared with</th><th className="th">Metric</th><th className="th text-right">Mean difference (D − other)</th><th className="th">95% interval</th><th className="th text-right">Seeds</th><th className="th">Interval excludes 0</th></tr></thead>
        <tbody>
          {batch.comparisons.map((c, i) => {
            const excludes = c.low !== null && c.high !== null && (c.low > 0 || c.high < 0);
            return (
              <tr key={i}>
                <td className="td">{labels[c.b] ?? c.b}</td>
                <td className="td text-fg-muted">{metricLabels[c.metric] ?? c.metric}</td>
                <td className="td num text-right">{fmtSigned(c.mean, 3)}</td>
                <td className="td num text-fg-muted">{c.low !== null && c.high !== null ? `[${c.low.toFixed(3)}, ${c.high.toFixed(3)}]` : "n/a (one seed)"}</td>
                <td className="td num text-right">{c.n}</td>
                <td className="td">{c.low === null ? <span className="text-fg-faint">—</span> : <Badge tone={excludes ? "accent" : "neutral"}>{excludes ? "yes" : "no"}</Badge>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="text-2xs text-fg-faint px-3 py-2">{batch.comparisons[0].method}. An interval excluding zero with this few seeds is descriptive only; no significance is claimed.</p>
    </div>
  );
}

function PerTask({ detail, labels, categoryFilter }: { detail: BenchmarkBatchDetail; labels: Record<string, string>; categoryFilter: string }) {
  const names = detail.summary.configurations;
  const rows = useMemo(() => {
    const byTask = new Map<string, { category: string; executor: string; cells: Record<string, { scores: number[]; completed: number; skipped: number; errors: string[] }> }>();
    for (const run of detail.runs) {
      for (const t of run.per_task) {
        const row = byTask.get(t.task_id) ?? { category: t.category, executor: String(t.executor ?? ""), cells: {} };
        const cell = (row.cells[run.configuration] ??= { scores: [], completed: 0, skipped: 0, errors: [] });
        if (t.skipped) cell.skipped += 1;
        else {
          if (typeof t.score === "number") cell.scores.push(t.score);
          if (t.completed) cell.completed += 1;
          if (typeof t.error === "string" && t.error) cell.errors.push(t.error);
        }
        byTask.set(t.task_id, row);
      }
    }
    return [...byTask.entries()].map(([id, row]) => ({ id, ...row }));
  }, [detail]);
  const shown = rows.filter((r) => !categoryFilter || r.category === categoryFilter);
  return (
    <div className="overflow-auto max-h-[640px]">
      <table className="w-full text-xs">
        <thead><tr><th className="th sticky left-0 z-10">Task</th><th className="th">Category</th>{names.map((n) => <th key={n} className="th text-right">{labels[n] ?? n}</th>)}</tr></thead>
        <tbody>
          {shown.map((row) => (
            <tr key={row.id} className="hover:bg-ink-850">
              <td className="td font-mono sticky left-0 bg-ink-900">{row.id}{row.executor === "mock" && <span className="ml-1.5"><SimulatedBadge label="sim" title="Mock executor: experiment metrics in this task are simulated" /></span>}</td>
              <td className="td text-fg-muted whitespace-nowrap">{humanize(row.category)}</td>
              {names.map((n) => {
                const cell = row.cells[n];
                if (!cell) return <td key={n} className="td text-right text-fg-faint">—</td>;
                if (!cell.scores.length) return <td key={n} className="td text-right text-fg-faint">{cell.skipped ? "skipped" : "—"}</td>;
                const mean = cell.scores.reduce((a, b) => a + b, 0) / cell.scores.length;
                return (
                  <td key={n} className={cx("td num text-right", mean >= 0.999 ? "text-ok" : mean <= 0.001 ? "text-bad" : "text-warn")} title={`${cell.completed}/${cell.scores.length} seeds completed${cell.errors.length ? ` · ${cell.errors[0]}` : ""}`}>
                    {mean.toFixed(2)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-2xs text-fg-faint px-3 py-2">Mean grader score over seeds for each task and configuration. Hover a cell for completion count and the first recorded error.</p>
    </div>
  );
}

function Centre({ data }: { data: BenchmarksOut }) {
  const [tab, setTab] = useState<Tab>("results");
  const [batchId, setBatchId] = useState<string | null>(null);
  const [group, setGroup] = useState<"system" | "ablation">("system");
  const [category, setCategory] = useState("");
  const batch = data.batches.find((b) => b.batch_id === batchId) ?? data.batches[0];
  const detail = useBenchmarkBatch(tab === "tasks" && batch ? batch.batch_id : null);
  const all = useMemo(() => [...data.configurations, ...data.ablations], [data]);
  const labels = useMemo(() => Object.fromEntries(all.map((c) => [c.name, c.label])), [all]);
  const metricLabels = useMemo(() => Object.fromEntries(data.metrics.map((m) => [m.key, m.label])), [data.metrics]);
  const kinds = useMemo(() => Object.fromEntries(all.map((c) => [c.name, c.kind])), [all]);
  const names = batch ? batch.configurations.filter((n) => (group === "system" ? kinds[n] !== "ablation" : kinds[n] === "ablation" || n === REFERENCE)) : [];
  const categories = Object.keys(data.suite.categories);
  const env = (batch?.environment ?? {}) as Record<string, unknown>;
  const tasks = data.tasks.filter((t) => !category || t.category === category);

  const categorySelect = (
    <select className="input !w-auto !py-1 text-xs" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category filter">
      <option value="">All categories</option>
      {categories.map((c) => <option key={c} value={c}>{humanize(c)} ({data.suite.categories[c]})</option>)}
    </select>
  );

  return (
    <div className="space-y-5">
      <Notice tone="warn" title="Limitations: read before interpreting any number on this page">
        <ul className="list-disc pl-4 space-y-1 mt-1">{data.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
      </Notice>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Suite" value={<span className="text-lg">{data.suite.name} <span className="text-fg-muted text-sm">v{data.suite.version}</span></span>} hint={data.suite.description} />
        <Stat label="Tasks" value={data.suite.task_count} hint={`${categories.length} categories`} />
        <Stat label="Configurations" value={all.length} hint={`${data.configurations.length} systems · ${data.ablations.length} ablations`} />
        <Stat label="Stored batches" value={data.batches.length} tone={data.running ? "accent" : undefined} hint={data.running ? "A batch is running now" : "No batch running"} />
      </div>

      <StartBatch data={data} />

      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { key: "results", label: "Results" },
        { key: "tasks", label: "Per-task results" },
        { key: "suite", label: "Suite tasks", count: data.tasks.length },
        { key: "configurations", label: "Configurations and metrics" },
      ]} />

      {(tab === "results" || tab === "tasks") && !batch && (
        <div className="card">
          <Empty title={data.running ? "First batch in progress" : "No benchmark results yet"}>
            {data.running ? "Results are stored when the batch completes." : "Start a batch above, or run the command-line harness. Results are stored per (configuration, seed) and summarised here with intervals over seeds."}
          </Empty>
        </div>
      )}

      {(tab === "results" || tab === "tasks") && batch && (
        <Card title="Batch" actions={
          <>
            {env.provider === "mock" && <SimulatedBadge label="Mock LLM" title="Rule-based reasoning; tokens are estimates" />}
            <select className="input !w-auto !py-1 text-xs" value={batch.batch_id} onChange={(e) => setBatchId(e.target.value)} aria-label="Batch">
              {data.batches.map((b) => <option key={b.batch_id} value={b.batch_id}>{b.batch_id} · {b.seeds.length} seed{b.seeds.length === 1 ? "" : "s"}</option>)}
            </select>
          </>
        }>
          <KeyValue columns={2} items={[
            ["Started", fmtDateTime(batch.started_at)],
            ["Seeds", <span className="num">{batch.seeds.join(", ")} ({batch.seeds.length} per configuration)</span>],
            ["Runs", <span className="num">{batch.n_runs} = {batch.configurations.length} configurations × seeds</span>],
            ["LLM provider", String(env.provider ?? "—")],
            ["Sandbox available", env.docker_available === undefined ? "—" : env.docker_available ? "yes" : "no"],
            ["Wall time (first run)", fmtDuration(typeof env.wall_seconds === "number" ? env.wall_seconds : null)],
            ["Python / scikit-learn", `${String(env.python ?? "—")} / ${String(env.scikit_learn ?? "—")}`],
            ["Git commit", <span className="font-mono">{String(env.git_commit ?? "not a git checkout")}</span>],
          ]} />
          {batch.skipped_tasks.length > 0 && <div className="mt-3"><Notice tone="warn" title="Skipped tasks">These tasks need the Docker sandbox, which was unavailable; they are excluded from every aggregate: <span className="font-mono">{batch.skipped_tasks.join(", ")}</span></Notice></div>}
          {batch.seeds.length < 2 && <div className="mt-3"><Notice tone="warn">Only one seed: no interval can be computed for any metric.</Notice></div>}
        </Card>
      )}

      {tab === "results" && batch && (
        <>
          <div className="flex items-center gap-1.5">
            <button className={cx("btn", group === "system" && "!border-accent !text-fg")} onClick={() => setGroup("system")}>Systems A–D</button>
            <button className={cx("btn", group === "ablation" && "!border-accent !text-fg")} onClick={() => setGroup("ablation")}>Ablations relative to D</button>
          </div>
          {names.length === 0 ? <div className="card"><Empty title="No configurations of this kind in the batch" /></div> : (
            <>
              <Card title="Mean with 95% t-interval over seeds" bodyClass="p-0" actions={<span className="text-2xs text-fg-faint">Bold: best mean in the row</span>}>
                <ResultsTable batch={batch} metrics={data.metrics} names={names} labels={labels} />
              </Card>
              <MetricChart batch={batch} metrics={data.metrics} names={names} labels={labels} />
              <Card title="Correctness by task category" bodyClass="p-0"><CategoryTable batch={batch} names={names} labels={labels} /></Card>
            </>
          )}
          <Card title="Paired differences against D · Adaptive AEGIS" bodyClass="p-0"><Comparisons batch={batch} labels={labels} metricLabels={metricLabels} /></Card>
        </>
      )}

      {tab === "tasks" && batch && (
        <Card title={`Per-task results · ${batch.batch_id}`} bodyClass="p-0" actions={categorySelect}>
          <Query query={detail} loadingLabel="Loading batch detail">{(d) => <PerTask detail={d} labels={labels} categoryFilter={category} />}</Query>
        </Card>
      )}

      {tab === "suite" && (
        <Card title="Suite tasks" bodyClass="p-0" actions={categorySelect}>
          {data.tasks.length === 0 ? <Empty title="The suite defines no tasks">Task definitions are loaded from the benchmark suite directory.</Empty> : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead><tr><th className="th">ID</th><th className="th">Category</th><th className="th">Task</th><th className="th">Grader</th><th className="th">Executor</th><th className="th text-right">Episodes</th><th className="th">Injected faults</th></tr></thead>
                <tbody>
                  {tasks.map((t) => (
                    <tr key={t.id} className="hover:bg-ink-850">
                      <td className="td font-mono text-fg whitespace-nowrap">{t.id}</td>
                      <td className="td text-fg-muted whitespace-nowrap">{humanize(t.category)}</td>
                      <td className="td max-w-xl"><span className="text-fg">{t.title}</span><span className="block text-2xs text-fg-muted">{t.description}</span></td>
                      <td className="td text-fg-muted">{t.grader}</td>
                      <td className="td">{t.executor === "mock" ? <SimulatedBadge label="mock" title="Simulated experiment metrics" /> : <Badge tone="ok">{t.executor}</Badge>}</td>
                      <td className="td num text-right">{t.episodes ?? "—"}</td>
                      <td className="td font-mono text-2xs text-fg-muted break-all">{t.faults && Object.keys(t.faults as object).length ? JSON.stringify(t.faults) : ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {tab === "configurations" && (
        <>
          <Card title="Configurations and ablations" bodyClass="p-0">
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead><tr><th className="th">Configuration</th><th className="th">Kind</th><th className="th">Routing</th><th className="th">Single agent</th><th className="th">Dynamic agents</th><th className="th">Memory</th><th className="th">Review</th><th className="th">Adaptive allocation</th></tr></thead>
                <tbody>
                  {all.map((c: BenchmarkConfiguration) => (
                    <tr key={c.name}>
                      <td className="td max-w-md"><span className="text-fg font-medium">{c.label}</span> <span className="font-mono text-2xs text-fg-faint">{c.name}</span><span className="block text-2xs text-fg-muted">{c.description}</span></td>
                      <td className="td"><Badge tone={c.kind === "system" ? "accent" : "neutral"}>{c.kind}</Badge></td>
                      <td className="td font-mono">{c.routing}</td>
                      {[c.single_agent, c.dynamic_agents, c.memory, c.review, c.adaptive_allocation].map((on, i) => <td key={i} className={cx("td", on ? "text-ok" : "text-fg-faint")}>{on ? "on" : "off"}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card title="Metric definitions" bodyClass="p-0">
            <table className="w-full text-xs">
              <thead><tr><th className="th">Metric</th><th className="th">Direction</th><th className="th">Definition</th></tr></thead>
              <tbody>{data.metrics.map((m) => <tr key={m.key}><td className="td text-fg whitespace-nowrap">{m.label} <span className="font-mono text-2xs text-fg-faint">{m.key}</span></td><td className="td text-fg-muted whitespace-nowrap">{m.higher_is_better ? "higher is better" : "lower is better"}</td><td className="td text-fg-muted">{m.description}</td></tr>)}</tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}

export default function BenchmarksPage() {
  const benchmarks = useBenchmarks();
  return (
    <>
      <PageHeader title="Benchmark centre" subtitle="Reproducible tasks with planted ground truth, run through the real orchestrator under each system configuration and ablation." actions={benchmarks.data?.running ? <StatusBadge status="running" /> : undefined} />
      <Query query={benchmarks} loadingLabel="Loading benchmarks">{(data) => <Centre data={data} />}</Query>
    </>
  );
}
