import { Fragment, useMemo, useState } from "react";
import { Drawer } from "../components/Drawer";
import { RunScope } from "../components/RunScope";
import { Badge, Card, Empty, Hash, KeyValue, PageHeader, ProgressBar, Query, SimulatedBadge, Stat, StatusBadge, Tabs, cx } from "../components/ui";
import { ModelComparisonChart, ReplicationChart, SearchCharts } from "../features/experiments/Charts";
import { EvaluationCard, LeakageCard, NoEvaluations, ReviewCard } from "../features/experiments/EvaluationPanels";
import { bestRun, classifyEvaluations, groupExperiments, meanStd, metricLabel, metricOf } from "../features/experiments/helpers";
import { ExperimentDetail } from "../features/experiments/RunDetail";
import { useRunContext } from "../features/RunContext";
import { useExperiments } from "../hooks/queries";
import { fmtDuration, fmtMetric, fmtNumber, fmtPercent, humanize } from "../services/format";
import type { Experiment, ExperimentsOut, Run } from "../types/api";

type Tab = "experiments" | "analysis" | "evaluation" | "reproducibility";

function statusOf(experiment: Experiment): string {
  const statuses = experiment.runs.map((r) => r.status);
  if (!statuses.length) return "queued";
  if (statuses.includes("running")) return "running";
  if (statuses.every((s) => s === "succeeded")) return "succeeded";
  if (statuses.some((s) => s === "succeeded")) return "partial";
  return statuses.includes("timeout") ? "timeout" : "failed";
}

function ExperimentRow({ experiment, metric, onOpen }: { experiment: Experiment; metric: string; onOpen: () => void }) {
  const best = bestRun(experiment, metric);
  const replication = experiment.kind === "replication";
  const tests = experiment.runs.filter((r) => r.status === "succeeded").map((r) => metricOf(r, "test", metric)).filter((v): v is number => v !== null);
  const spread = replication ? meanStd(tests) : null;
  const reported = best ? metricOf(best, "test", metric) : null;
  const verified = best?.verified_metrics?.test?.[metric];
  const discrepancies = experiment.runs.map((r) => r.verified_metrics?.max_abs_discrepancy).filter((v): v is number => typeof v === "number");
  const maxDiscrepancy = discrepancies.length ? Math.max(...discrepancies) : null;
  const unverified = experiment.runs.filter((r) => r.status === "succeeded" && !r.verified_metrics).length;
  const simulated = experiment.runs.some((r) => r.simulated);
  const status = statusOf(experiment);
  const spec = experiment.spec as { model?: string; resampling?: string; class_weight?: string | null; threshold?: string };
  const variant = [spec.class_weight ? "class-weighted" : null, spec.resampling && spec.resampling !== "none" ? spec.resampling : null, spec.threshold === "tuned" ? "tuned threshold" : null].filter(Boolean).join(", ");
  return (
    <tr className="hover:bg-ink-850 cursor-pointer" onClick={onOpen}>
      <td className="td">
        <span className="font-mono text-fg">{experiment.key}</span>
        {simulated && <span className="ml-1.5"><SimulatedBadge /></span>}
        <span className="block text-2xs text-fg-muted">{experiment.name}</span>
      </td>
      <td className="td font-mono text-fg-muted">{experiment.hypothesis ?? "—"}</td>
      <td className="td text-fg-muted">{spec.model ?? "—"}{variant && <span className="block text-2xs text-fg-faint">{variant}</span>}</td>
      <td className="td num text-right">{experiment.runs.length}</td>
      <td className="td num text-right">{best ? fmtMetric(metricOf(best, "val", metric)) : "—"}</td>
      <td className="td num text-right">
        {spread ? <span title={`${spread.n} partitions`}>{fmtMetric(spread.mean)}{spread.std !== null && <span className="text-fg-faint"> ± {fmtMetric(spread.std)}</span>}</span> : fmtMetric(reported)}
      </td>
      <td className="td num text-right">{replication ? <span className="text-fg-faint">per run</span> : fmtMetric(typeof verified === "number" ? verified : null)}</td>
      <td className={cx("td num text-right", maxDiscrepancy !== null && maxDiscrepancy > 1e-6 ? "text-bad" : "text-fg-muted")}>
        {maxDiscrepancy === null ? "—" : maxDiscrepancy === 0 ? "0" : maxDiscrepancy.toExponential(1)}
        {unverified > 0 && <span className="block text-2xs text-warn">{unverified} unverified</span>}
      </td>
      <td className="td num text-right text-fg-muted">{fmtDuration(experiment.runs.reduce((sum, r) => sum + (r.duration_s ?? 0), 0))}</td>
      <td className="td">{status === "partial" ? <Badge tone="warn">Partial</Badge> : <StatusBadge status={status} />}</td>
    </tr>
  );
}

function ExperimentsTable({ data, metric, onOpen }: { data: ExperimentsOut; metric: string; onOpen: (id: string) => void }) {
  const groups = useMemo(() => groupExperiments(data.experiments), [data.experiments]);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr>
            <th className="th">Experiment</th><th className="th">Hyp.</th><th className="th">Model</th><th className="th text-right">Runs</th>
            <th className="th text-right">Val {metricLabel(metric)}</th><th className="th text-right">Test {metricLabel(metric)} (reported)</th>
            <th className="th text-right">Test (verified)</th><th className="th text-right">Max discrepancy</th><th className="th text-right">Sandbox time</th><th className="th">Status</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((group) => (
            <Fragment key={`${group.generation}-${group.kind}`}>
              <tr>
                <td colSpan={10} className="px-3 py-1.5 bg-ink-850 border-b border-ink-700 text-2xs uppercase tracking-wider text-fg-muted">
                  Generation {group.generation} · {humanize(group.kind)} <span className="text-fg-faint num normal-case">({group.experiments.length})</span>
                </td>
              </tr>
              {group.experiments.map((experiment) => <ExperimentRow key={experiment.id} experiment={experiment} metric={metric} onOpen={() => onOpen(experiment.id)} />)}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function BudgetCard({ data }: { data: ExperimentsOut }) {
  const { used, max_experiment_runs: max } = data.budget;
  const fraction = max ? Math.min(1, used / max) : null;
  const allocation = data.allocation;
  return (
    <Card title="Sandbox budget and allocation">
      <div className="flex items-center gap-3">
        <div className="flex-1"><ProgressBar fraction={fraction} tone={fraction !== null && fraction > 0.9 ? "warn" : "accent"} /></div>
        <span className="text-xs num text-fg whitespace-nowrap">{used} / {max ?? "—"} runs{fraction !== null && <span className="text-fg-muted"> · {fmtPercent(fraction)}</span>}</span>
      </div>
      <p className="text-2xs text-fg-faint mt-1.5">Counts executed runs; results reused from an identical earlier run do not consume budget.</p>
      {allocation ? (
        <div className="mt-3">
          <KeyValue
            columns={2}
            items={[
              ["Allocation method", humanize(allocation.method ?? "—")],
              ["Budget at allocation", <span className="num">{allocation.budget_at_allocation ?? "—"} runs</span>],
              ["Optimisation trials", <span className="num">{allocation.optimization_trials ?? "—"}</span>],
              ["Replication splits", <span className="num">{allocation.replication_splits ?? "—"}</span>],
              ["Reproductions", <span className="num">{allocation.reproductions ?? "—"}</span>],
            ]}
          />
        </div>
      ) : (
        <p className="text-xs text-fg-faint mt-3">The Commander has not allocated the budget yet.</p>
      )}
    </Card>
  );
}

function Reproducibility({ data, run }: { data: ExperimentsOut; run: Run | undefined }) {
  const runs = data.experiments.flatMap((e) => e.runs.map((r) => ({ experiment: e.key, run: r })));
  const env = runs.find(({ run: r }) => r.environment)?.run.environment;
  const runtime = (env?.runtime ?? {}) as Record<string, unknown>;
  const dataset = data.dataset;
  return (
    <div className="space-y-5">
      <div className="grid lg:grid-cols-2 gap-5">
        <Card title="Dataset" actions={dataset?.kind === "synthetic" ? <SimulatedBadge label="Synthetic data" title="Generated dataset" /> : undefined}>
          {dataset ? (
            <KeyValue
              items={[
                ["Name", dataset.name],
                ["Kind", dataset.kind],
                ["SHA-256 checksum", <Hash value={dataset.checksum} length={24} />],
                ["Target column", <span className="font-mono">{dataset.target}</span>],
                ["Rows × features", <span className="num">{fmtNumber(dataset.profile?.n_rows)} × {fmtNumber(dataset.profile?.n_features)}</span>],
                ["Positive rate", <span className="num">{fmtPercent(dataset.profile?.positive_rate, 2)}</span>],
                ["Missing fraction", <span className="num">{fmtPercent(dataset.profile?.missing_fraction, 2)}</span>],
                ["Generator", dataset.generator ? <span className="font-mono text-2xs">{JSON.stringify(dataset.generator)}</span> : "—"],
                ["Split seed / search seed", <span className="num">{run?.config.split_seed ?? "—"} / {run?.config.search_seed ?? "—"}</span>],
              ]}
            />
          ) : <p className="text-xs text-fg-faint">The dataset has not been prepared yet.</p>}
        </Card>
        <Card title="Execution environment" actions={env?.simulated ? <SimulatedBadge /> : undefined}>
          {env ? (
            <>
              <KeyValue
                items={[
                  ["Executor", env.executor ?? "—"],
                  ["Sandbox image", <span className="font-mono">{env.policy?.image ?? "—"}</span>],
                  ["CPU / memory / PIDs", `${env.policy?.cpus ?? "—"} / ${env.policy?.memory_mb ?? "—"} MB / ${env.policy?.pids_limit ?? "—"}`],
                  ["Timeout", `${env.policy?.timeout_s ?? "—"} s`],
                  ["Network", env.policy?.network ?? "—"],
                  ["Python", String(runtime.python ?? "—")],
                  ["Platform", String(runtime.platform ?? "—")],
                ]}
              />
              <div className="mt-2.5 flex flex-wrap gap-1">{(env.declared_dependencies ?? []).map((dep) => <Badge key={dep}><span className="font-mono">{dep}</span></Badge>)}</div>
              <p className="text-2xs text-fg-faint mt-2">Taken from the first recorded run; each run stores its own environment (open a run for details).</p>
            </>
          ) : <p className="text-xs text-fg-faint">No run has recorded an environment yet.</p>}
        </Card>
      </div>
      <Card title={`Run ledger (${runs.length})`} bodyClass="p-0">
        {runs.length === 0 ? <Empty title="No runs recorded" /> : (
          <div className="overflow-auto max-h-[520px]">
            <table className="w-full text-xs">
              <thead><tr><th className="th">Experiment</th><th className="th">Run hash</th><th className="th">Code SHA-256</th><th className="th text-right">Seed</th><th className="th text-right">Split seed</th><th className="th">Executor</th><th className="th text-right">Exit</th><th className="th">Verified</th></tr></thead>
              <tbody>
                {runs.map(({ experiment, run: r }) => (
                  <tr key={r.id}>
                    <td className="td font-mono">{experiment}{r.trial_number !== null && <span className="text-fg-faint"> #{r.trial_number}</span>}</td>
                    <td className="td"><Hash value={r.run_hash} length={16} /></td>
                    <td className="td"><Hash value={r.code_sha256} length={16} /></td>
                    <td className="td num text-right">{r.seed}</td>
                    <td className="td num text-right">{r.split_seed ?? "—"}</td>
                    <td className="td">{r.executor} {r.simulated && <SimulatedBadge label="sim" />}{r.reused_from && <span className="text-fg-faint"> reused</span>}</td>
                    <td className="td num text-right">{r.exit_code ?? "—"}</td>
                    <td className="td">{r.verified_metrics ? <Badge tone={(r.verified_metrics.max_abs_discrepancy ?? 1) <= 1e-6 ? "ok" : "bad"}>{(r.verified_metrics.max_abs_discrepancy ?? 1) <= 1e-6 ? "match" : "mismatch"}</Badge> : <span className="text-fg-faint">—</span>}</td>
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

function Laboratory({ data, run }: { data: ExperimentsOut; run: Run | undefined }) {
  const [tab, setTab] = useState<Tab>("experiments");
  const [openId, setOpenId] = useState<string | null>(null);
  const classified = useMemo(() => classifyEvaluations(data.evaluations), [data.evaluations]);
  const latestEvaluation = classified.evaluations[classified.evaluations.length - 1]?.report;
  const metric = latestEvaluation?.primary_metric ?? run?.charter.primary_metric ?? "pr_auc";
  const allRuns = data.experiments.flatMap((e) => e.runs);
  const simulated = allRuns.filter((r) => r.simulated).length;
  const failed = allRuns.filter((r) => r.status === "failed" || r.status === "timeout").length;
  const verified = allRuns.filter((r) => r.verified_metrics && (r.verified_metrics.max_abs_discrepancy ?? 1) <= 1e-6).length;
  const open = data.experiments.find((e) => e.id === openId) ?? null;
  const running = run?.status === "running" || run?.status === "pending";

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Experiments" value={fmtNumber(data.experiments.length)} hint={`${allRuns.length} runs recorded`} badge={simulated ? <SimulatedBadge label={`${simulated} simulated`} /> : undefined} />
        <Stat label="Runs verified" value={`${verified} / ${allRuns.filter((r) => r.status === "succeeded").length}`} hint="Reported metrics recomputed from stored predictions" tone={verified && verified === allRuns.filter((r) => r.status === "succeeded").length ? "ok" : undefined} />
        <Stat label="Failed runs" value={fmtNumber(failed)} tone={failed ? "bad" : undefined} hint={allRuns.some((r) => r.status === "running") ? `${allRuns.filter((r) => r.status === "running").length} running now` : "Includes timeouts"} />
        <Stat label="Selected model" value={<span className="text-base font-mono break-all">{latestEvaluation?.selected_key ?? "—"}</span>} hint={latestEvaluation ? `By ${latestEvaluation.selection_basis}` : "Chosen by the evaluation task"} />
      </div>

      <Tabs<Tab>
        value={tab}
        onChange={setTab}
        tabs={[
          { key: "experiments", label: "Experiments", count: data.experiments.length },
          { key: "analysis", label: "Search and comparison" },
          { key: "evaluation", label: "Evaluation and review", count: classified.evaluations.length + classified.reviews.length + classified.leakage.length },
          { key: "reproducibility", label: "Reproducibility" },
        ]}
      />

      {tab === "experiments" && (
        <div className="space-y-5">
          <BudgetCard data={data} />
          <Card title="Experiments by generation and kind" bodyClass="p-0" actions={<span className="text-2xs text-fg-faint">Select a row for runs, metrics, logs and generated code</span>}>
            {data.experiments.length === 0 ? (
              <Empty title="No experiments yet">{running ? "Experiments are designed after research and hypothesis generation. Rows appear here as runs start." : "This run did not execute any experiment."}</Empty>
            ) : <ExperimentsTable data={data} metric={metric} onOpen={setOpenId} />}
          </Card>
        </div>
      )}

      {tab === "analysis" && (
        <div className="space-y-5">
          <ModelComparisonChart experiments={data.experiments} evaluation={latestEvaluation} metric={metric} />
          <SearchCharts experiments={data.experiments} metric={metric} />
          <ReplicationChart experiments={data.experiments} metric={metric} />
        </div>
      )}

      {tab === "evaluation" && (
        <div className="space-y-5">
          {classified.evaluations.length + classified.reviews.length + classified.leakage.length === 0 && <NoEvaluations running={!!running} />}
          {[...classified.evaluations].reverse().map(({ task, report }) => <EvaluationCard key={task} task={task} report={report} />)}
          {[...classified.reviews].map((entry, index) => ({ ...entry, round: index + 1 })).reverse().map(({ task, report, round }) => <ReviewCard key={task} task={task} report={report} round={round} />)}
          {classified.leakage.map(({ task, report }) => <LeakageCard key={task} task={task} report={report} />)}
        </div>
      )}

      {tab === "reproducibility" && <Reproducibility data={data} run={run} />}

      <Drawer open={!!open} onClose={() => setOpenId(null)} title={open?.name ?? ""} subtitle={<span className="font-mono">{open?.key}</span>} width="max-w-4xl">
        {open && <ExperimentDetail key={open.id} experiment={open} metric={metric} />}
      </Drawer>
    </div>
  );
}

function ExperimentsBody({ runId, run }: { runId: string; run: Run | undefined }) {
  const { live } = useRunContext();
  const experiments = useExperiments(runId, live);
  return <Query query={experiments} loadingLabel="Loading experiments">{(data) => <Laboratory key={runId} data={data} run={run} />}</Query>;
}

export default function ExperimentsPage() {
  return (
    <>
      <PageHeader title="Experiment laboratory" subtitle="Every experiment and run of the selected workflow: configuration, metrics as reported and as independently verified, search history, evaluation and adversarial review." />
      <RunScope>{(runId, run) => <ExperimentsBody runId={runId} run={run} />}</RunScope>
    </>
  );
}
