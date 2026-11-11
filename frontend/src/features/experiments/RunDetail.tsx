import { useState } from "react";
import { ArtifactContent, DownloadLink } from "../../components/ArtifactContent";
import { DrawerSection } from "../../components/Drawer";
import { JsonView } from "../../components/JsonView";
import { Badge, Hash, KeyValue, Notice, SimulatedBadge, StatusBadge, cx } from "../../components/ui";
import { fmtDateTime, fmtDuration, fmtMetric, shortId } from "../../services/format";
import type { Experiment, ExperimentRun } from "../../types/api";
import { metricLabel } from "./helpers";

const METRIC_ROWS = ["pr_auc", "roc_auc", "f1", "precision", "recall", "balanced_accuracy", "mcc", "brier"];
const ARTIFACT_ORDER = ["stdout.log", "stderr.log", "experiment.py", "spec.json", "metrics.json", "environment.json", "predictions.csv"];

function MetricsTable({ run }: { run: ExperimentRun }) {
  const m = run.metrics;
  const v = run.verified_metrics;
  if (!m) return <p className="text-xs text-fg-faint">No metrics were reported for this run.</p>;
  const cell = (value: unknown) => (typeof value === "number" ? fmtMetric(value) : "—");
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr>
            <th className="th">Metric</th>
            <th className="th text-right">Train</th>
            <th className="th text-right">Validation</th>
            <th className="th text-right">Test (reported)</th>
            <th className="th text-right">Test (verified)</th>
            <th className="th text-right">|Reported − verified|</th>
          </tr>
        </thead>
        <tbody>
          {METRIC_ROWS.filter((key) => m.test?.[key] !== undefined || m.val?.[key] !== undefined).map((key) => {
            const reported = m.test?.[key];
            const verified = v?.test?.[key];
            const diff = typeof reported === "number" && typeof verified === "number" ? Math.abs(reported - verified) : null;
            return (
              <tr key={key}>
                <td className="td text-fg-muted">{metricLabel(key)}</td>
                <td className="td num text-right">{cell(m.train?.[key])}</td>
                <td className="td num text-right">{cell(m.val?.[key])}</td>
                <td className="td num text-right">{cell(reported)}</td>
                <td className="td num text-right">{cell(verified)}</td>
                <td className={cx("td num text-right", diff !== null && diff > 1e-6 ? "text-bad" : "text-fg-muted")}>{diff === null ? "—" : diff === 0 ? "0" : diff.toExponential(2)}</td>
              </tr>
            );
          })}
          <tr>
            <td className="td text-fg-muted">Rows / positives</td>
            <td className="td num text-right">{m.train?.n ?? "—"} / {m.train?.positives ?? "—"}</td>
            <td className="td num text-right">{m.val?.n ?? "—"} / {m.val?.positives ?? "—"}</td>
            <td className="td num text-right">{m.test?.n ?? "—"} / {m.test?.positives ?? "—"}</td>
            <td className="td" colSpan={2} />
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function Verification({ run }: { run: ExperimentRun }) {
  const v = run.verified_metrics;
  if (!v) return <Badge tone="warn">Not verified</Badge>;
  const d = v.max_abs_discrepancy;
  if (typeof d !== "number") return <Badge tone="warn">Verification incomplete</Badge>;
  return d <= 1e-6 ? <Badge tone="ok">Verified · max discrepancy {d === 0 ? "0" : d.toExponential(1)}</Badge> : <Badge tone="bad">Mismatch · max discrepancy {d.toExponential(2)}</Badge>;
}

function RunPanel({ run }: { run: ExperimentRun }) {
  const artifacts = [...run.artifacts].sort((a, b) => {
    const ia = ARTIFACT_ORDER.indexOf(a.name);
    const ib = ARTIFACT_ORDER.indexOf(b.name);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });
  const [artifactId, setArtifactId] = useState<string | null>(null);
  const artifact = artifacts.find((a) => a.id === artifactId) ?? artifacts[0];
  const env = run.environment;
  const runtime = (env?.runtime ?? {}) as Record<string, unknown>;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={run.status} />
        {run.simulated && <SimulatedBadge title="Metrics of this run are simulated; no code was executed" />}
        {run.executor === "mock" && !run.simulated && <SimulatedBadge label="Mock executor" />}
        {run.reused_from && <Badge title={`Result reused from run ${run.reused_from}`}>Reused from {shortId(run.reused_from)}</Badge>}
        <Verification run={run} />
      </div>
      {run.error && <Notice tone="bad" title="Run error"><span className="font-mono whitespace-pre-wrap break-words">{run.error}</span></Notice>}

      <DrawerSection title="Train / validation / test metrics">
        <MetricsTable run={run} />
        {run.metrics && (
          <p className="text-2xs text-fg-faint mt-2">
            Decision threshold {typeof run.metrics.threshold === "number" ? run.metrics.threshold.toFixed(3) : "—"} · fit on {run.metrics.n_fit_rows ?? "—"} rows, {run.metrics.n_features_in ?? "—"} features · fit time {fmtDuration(run.metrics.fit_seconds)}. Verified metrics are recomputed from stored predictions.
          </p>
        )}
      </DrawerSection>

      <DrawerSection title="Run configuration"><JsonView value={run.config} maxHeight={220} /></DrawerSection>

      <DrawerSection title="Reproducibility">
        <KeyValue
          items={[
            ["Run hash", <Hash value={run.run_hash} length={20} />],
            ["Code SHA-256", <Hash value={run.code_sha256} length={20} />],
            ["Model seed", <span className="num">{run.seed}</span>],
            ["Split seed", <span className="num">{run.split_seed ?? "—"}</span>],
            ["Trial / sampler", run.trial_number === null ? "—" : `#${run.trial_number} · ${run.sampler ?? "—"}`],
            ["Test index SHA-256", <Hash value={run.metrics?.test_index_sha256} length={20} />],
            ["Dataset", env?.dataset?.name ?? "—"],
            ["Dataset checksum", <Hash value={env?.dataset?.checksum} length={20} />],
            ["Executor", <span className="inline-flex items-center gap-1.5">{run.executor}{run.simulated && <SimulatedBadge />}</span>],
            ["Exit code", run.exit_code ?? "—"],
            ["Started", fmtDateTime(run.started_at)],
            ["Duration", fmtDuration(run.duration_s)],
            ["Python", String(runtime.python ?? "—")],
            ["Platform", String(runtime.platform ?? "—")],
            ["Libraries", ["numpy", "pandas", "scikit_learn"].filter((k) => runtime[k]).map((k) => `${k} ${String(runtime[k])}`).join(" · ") || "—"],
            ["Sandbox policy", env?.policy ? `${env.policy.image ?? "—"} · ${env.policy.cpus ?? "—"} CPU · ${env.policy.memory_mb ?? "—"} MB · ${env.policy.timeout_s ?? "—"} s · network ${env.policy.network ?? "—"}` : "—"],
          ]}
        />
        {env?.declared_dependencies && env.declared_dependencies.length > 0 && (
          <div className="mt-2.5 flex flex-wrap gap-1">{env.declared_dependencies.map((dep) => <Badge key={dep}><span className="font-mono">{dep}</span></Badge>)}</div>
        )}
      </DrawerSection>

      <DrawerSection title="Logs, generated code and files">
        {artifacts.length === 0 ? (
          <p className="text-xs text-fg-faint">{run.reused_from ? "Reused result: artifacts belong to the original run." : "No artifacts were stored for this run."}</p>
        ) : (
          <>
            <div className="flex flex-wrap gap-1 mb-2.5">
              {artifacts.map((a) => (
                <button key={a.id} onClick={() => setArtifactId(a.id)} className={cx("rounded border px-2 py-1 font-mono text-2xs", a.id === artifact?.id ? "border-accent text-fg bg-accent/10" : "border-ink-600 text-fg-muted hover:text-fg")}>
                  {a.name}
                </button>
              ))}
            </div>
            {artifact && (
              <>
                <div className="flex items-center justify-between gap-3 mb-2">
                  <span className="text-2xs text-fg-faint">{artifact.kind} · sha256 <Hash value={artifact.sha256} /></span>
                  <DownloadLink artifact={artifact} />
                </div>
                <ArtifactContent key={artifact.id} artifact={artifact} maxHeight={420} />
              </>
            )}
          </>
        )}
      </DrawerSection>
    </div>
  );
}

/** Drawer body for one experiment: its specification and a selectable list of its runs. */
export function ExperimentDetail({ experiment, metric, initialRunId }: { experiment: Experiment; metric: string; initialRunId?: string | null }) {
  const [runId, setRunId] = useState<string | null>(initialRunId ?? null);
  const run = experiment.runs.find((r) => r.id === runId) ?? experiment.runs[0];
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge tone="accent">{experiment.kind}</Badge>
        <Badge>generation {experiment.generation}</Badge>
        {experiment.hypothesis && <Badge tone="violet">hypothesis {experiment.hypothesis}</Badge>}
        {experiment.search?.sampler && <Badge>sampler {experiment.search.sampler}</Badge>}
        {experiment.search?.source && <Badge>replicates {experiment.search.source}</Badge>}
      </div>
      <DrawerSection title="Experiment specification"><JsonView value={experiment.spec} maxHeight={200} /></DrawerSection>
      <DrawerSection title={`Runs (${experiment.runs.length})`}>
        {experiment.runs.length === 0 ? (
          <p className="text-xs text-fg-faint">No runs have started for this experiment.</p>
        ) : (
          <div className="overflow-x-auto max-h-56 overflow-y-auto border border-ink-700 rounded">
            <table className="w-full text-xs">
              <thead>
                <tr><th className="th">Run</th><th className="th">Status</th><th className="th text-right">Trial</th><th className="th text-right">Seed</th><th className="th text-right">Split</th><th className="th text-right">Val {metricLabel(metric)}</th><th className="th text-right">Test {metricLabel(metric)}</th><th className="th text-right">Time</th></tr>
              </thead>
              <tbody>
                {experiment.runs.map((r) => (
                  <tr key={r.id} onClick={() => setRunId(r.id)} className={cx("cursor-pointer hover:bg-ink-850", r.id === run?.id && "bg-accent/10")}>
                    <td className="td font-mono">{shortId(r.id)}{r.simulated && <span className="ml-1.5"><SimulatedBadge label="sim" /></span>}{r.reused_from && <span className="ml-1.5 text-fg-faint">reused</span>}</td>
                    <td className="td"><StatusBadge status={r.status} /></td>
                    <td className="td num text-right">{r.trial_number ?? "—"}</td>
                    <td className="td num text-right">{r.seed}</td>
                    <td className="td num text-right">{r.split_seed ?? "—"}</td>
                    <td className="td num text-right">{fmtMetric(r.metrics?.val?.[metric])}</td>
                    <td className="td num text-right">{fmtMetric(r.metrics?.test?.[metric])}</td>
                    <td className="td num text-right text-fg-muted">{fmtDuration(r.duration_s)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </DrawerSection>
      {run && (
        <div className="border-t border-ink-700 pt-4">
          <h3 className="text-xs font-semibold text-fg mb-3">Run <span className="font-mono">{shortId(run.id)}</span></h3>
          <RunPanel key={run.id} run={run} />
        </div>
      )}
    </>
  );
}
