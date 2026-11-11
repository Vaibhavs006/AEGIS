import { JsonView } from "../../components/JsonView";
import { Badge, Card, Empty, KeyValue, Notice, StatusBadge, cx } from "../../components/ui";
import { fmtMetric, fmtSigned, humanize, shortId } from "../../services/format";
import type { EvaluationReport, LeakageReport, ReviewReport, Severity } from "../../types/api";
import { metricLabel } from "./helpers";

const SEVERITIES: Severity[] = ["critical", "major", "minor", "info"];

function SeverityCounts({ findings }: { findings: { severity: Severity }[] }) {
  return (
    <span className="flex flex-wrap gap-1">
      {SEVERITIES.map((severity) => {
        const n = findings.filter((f) => f.severity === severity).length;
        return n ? <Badge key={severity} tone={severity === "critical" ? "bad" : severity === "major" ? "warn" : "neutral"}>{n} {severity}</Badge> : null;
      })}
      {findings.length === 0 && <Badge tone="ok">no findings</Badge>}
    </span>
  );
}

const ci = (low: number | null, high: number | null) => (low === null || high === null ? "—" : `[${fmtSigned(low)}, ${fmtSigned(high)}]`);

export function EvaluationCard({ task, report }: { task: string; report: EvaluationReport }) {
  const supported = report.claims.filter((c) => c.supported).length;
  return (
    <Card title={<span>Evaluation report <span className="font-mono normal-case text-fg-muted ml-1">{task}</span></span>} actions={<><Badge>{report.design.replace(/_/g, " ")} · n={report.n_splits}</Badge><Badge tone={supported ? "ok" : "neutral"}>{supported} of {report.claims.length} claims supported</Badge></>} bodyClass="p-0">
      <div className="p-4 space-y-3">
        {report.narrative && <p className="text-xs text-fg leading-relaxed">{report.narrative}</p>}
        <KeyValue
          columns={2}
          items={[
            ["Primary metric", metricLabel(report.primary_metric)],
            ["Selected model", <span className="font-mono text-accent-strong">{report.selected_key}</span>],
            ["Baseline", <span className="font-mono">{report.baseline_key}</span>],
            ["Selection basis", report.selection_basis],
            ["Bootstrap resamples", report.bootstrap_samples],
            ["Multiple-comparison correction", report.multiple_comparison_correction ?? "none"],
          ]}
        />
        {Object.keys(report.criteria_met).length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="label mr-1">Success criteria</span>
            {Object.entries(report.criteria_met).map(([name, met]) => <Badge key={name} tone={met ? "ok" : "bad"}>{name}: {met ? "met" : "not met"}</Badge>)}
          </div>
        )}
        {report.failed_runs.length > 0 && <Notice tone="warn" title="Failed runs excluded">{report.failed_runs.join(", ")}</Notice>}
      </div>

      <div className="overflow-x-auto border-t border-ink-700">
        <table className="w-full text-xs">
          <thead>
            <tr>
              <th className="th">Model</th><th className="th text-right">Seeds</th><th className="th text-right">Val</th><th className="th text-right">Test</th>
              <th className="th text-right">Δ vs baseline</th><th className="th">Confidence interval</th><th className="th">Significant</th><th className="th">Metrics verified</th><th className="th text-right">Max discrepancy</th>
            </tr>
          </thead>
          <tbody>
            {report.comparisons.map((c) => (
              <tr key={c.experiment_key} className={cx(c.experiment_key === report.selected_key && "bg-accent/5")}>
                <td className="td">
                  <span className="font-mono text-fg">{c.experiment_key}</span>
                  {c.experiment_key === report.selected_key && <Badge tone="accent" className="ml-1.5">selected</Badge>}
                  {c.experiment_key === report.baseline_key && <Badge className="ml-1.5">baseline</Badge>}
                  <span className="block text-2xs text-fg-muted">{c.name}</span>
                </td>
                <td className="td num text-right">{c.n_seeds}</td>
                <td className="td num text-right">{fmtMetric(c.val_metric)}</td>
                <td className="td num text-right">{fmtMetric(c.test_metric)}</td>
                <td className={cx("td num text-right", c.delta_vs_baseline === null ? "" : c.delta_vs_baseline > 0 ? "text-ok" : "text-bad")}>{fmtSigned(c.delta_vs_baseline)}</td>
                <td className="td num text-fg-muted" title={c.ci_method ?? undefined}>{ci(c.ci_low, c.ci_high)}</td>
                <td className="td">{c.significant === null ? <span className="text-fg-faint">—</span> : <Badge tone={c.significant ? "accent" : "neutral"}>{c.significant ? "yes" : "no"}</Badge>}</td>
                <td className="td"><Badge tone={c.metrics_verified ? "ok" : "bad"}>{c.metrics_verified ? "verified" : "mismatch"}</Badge></td>
                <td className="td num text-right text-fg-muted">{c.max_metric_discrepancy === 0 ? "0" : c.max_metric_discrepancy.toExponential(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="p-4 border-t border-ink-700 grid lg:grid-cols-2 gap-5">
        <div>
          <div className="label mb-2">Claims</div>
          {report.claims.length === 0 ? <p className="text-xs text-fg-faint">The report makes no quantitative claims.</p> : (
            <ul className="space-y-2">
              {report.claims.map((claim, index) => (
                <li key={index} className={cx("rounded border px-3 py-2 text-xs", claim.supported ? "border-ok/30 bg-ok/5" : "border-ink-700 bg-ink-850")}>
                  <div className="flex items-start justify-between gap-3">
                    <span className="text-fg">{claim.text}</span>
                    <Badge tone={claim.supported ? "ok" : "warn"}>{claim.supported ? "supported" : "not supported"}</Badge>
                  </div>
                  <div className="text-2xs text-fg-muted mt-1 num">
                    {claim.experiment_key} · Δ {metricLabel(claim.metric)} {fmtSigned(claim.delta)} {ci(claim.ci_low, claim.ci_high)}
                  </div>
                  <div className="text-2xs text-fg-faint mt-0.5">{claim.basis}</div>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="space-y-4">
          <div>
            <div className="label mb-2">Hypothesis verdicts</div>
            {report.hypothesis_verdicts.length === 0 ? <p className="text-xs text-fg-faint">None.</p> : (
              <ul className="space-y-1.5">
                {report.hypothesis_verdicts.map((v) => (
                  <li key={v.hypothesis_key} className="text-xs flex gap-2.5">
                    <span className="font-mono text-fg shrink-0 w-7">{v.hypothesis_key}</span>
                    <span className="shrink-0"><StatusBadge status={v.status} pulse={false} /></span>
                    <span className="text-fg-muted">{v.rationale}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <div className="label mb-2">Limitations stated by the evaluator</div>
            <ul className="list-disc pl-4 text-xs text-fg-muted space-y-1">{report.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
          </div>
        </div>
      </div>
    </Card>
  );
}

export function ReviewCard({ round, task, report }: { round: number; task: string; report: ReviewReport }) {
  const repro = report.reproduction ?? {};
  const ordered = [...report.findings].sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity));
  return (
    <Card title={<span>Adversarial review · round {round} <span className="font-mono normal-case text-fg-muted ml-1">{task}</span></span>} actions={<><SeverityCounts findings={report.findings} /><StatusBadge status={report.verdict} pulse={false} /></>}>
      <div className="space-y-3">
        {report.narrative && <p className="text-xs text-fg leading-relaxed">{report.narrative}</p>}
        {report.required_actions.length > 0 && <Notice tone="warn" title="Required actions">{report.required_actions.join(", ")}</Notice>}
        {ordered.length === 0 ? <p className="text-xs text-fg-faint">The reviewer raised no findings.</p> : (
          <ul className="space-y-2">
            {ordered.map((finding, index) => (
              <li key={index} className="rounded border border-ink-700 bg-ink-850 px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={finding.severity} pulse={false} />
                  <span className="font-mono text-fg">{finding.check}</span>
                  {finding.required_action && <Badge tone="warn">requires: {finding.required_action}</Badge>}
                </div>
                <p className="text-fg-muted mt-1.5">{finding.detail}</p>
                {finding.claim && <p className="text-2xs text-fg-faint mt-1">Claim: {finding.claim}</p>}
                {Object.keys(finding.evidence ?? {}).length > 0 && <p className="font-mono text-2xs text-fg-faint mt-1 break-all">{JSON.stringify(finding.evidence)}</p>}
              </li>
            ))}
          </ul>
        )}
        <div className="grid md:grid-cols-2 gap-4">
          <div>
            <div className="label mb-1.5">Independent reproduction</div>
            {repro.attempted ? (
              <KeyValue
                items={[
                  ["Result", <Badge tone={repro.reproduced ? "ok" : "bad"}>{repro.reproduced ? "reproduced" : "not reproduced"}</Badge>],
                  ["Max absolute difference", <span className="num">{typeof repro.max_abs_difference === "number" ? (repro.max_abs_difference === 0 ? "0" : repro.max_abs_difference.toExponential(2)) : "—"}</span>],
                  ["Original run", <span className="font-mono">{shortId(String(repro.original_run_id ?? ""))}</span>],
                  ["Reproduction run", <span className="font-mono">{shortId(String(repro.run_id ?? ""))}</span>],
                  ["Simulated", repro.simulated ? <Badge tone="warn">yes</Badge> : "no"],
                ]}
              />
            ) : Object.keys(repro).length ? <JsonView value={repro} maxHeight={120} /> : <p className="text-xs text-fg-faint">Not attempted.</p>}
          </div>
          <div>
            <div className="label mb-1.5">Checks run ({report.checks_run.length})</div>
            <div className="flex flex-wrap gap-1">{report.checks_run.map((check) => <Badge key={check}>{humanize(check).toLowerCase()}</Badge>)}</div>
          </div>
        </div>
      </div>
    </Card>
  );
}

export function LeakageCard({ task, report }: { task: string; report: LeakageReport }) {
  return (
    <Card title={<span>Leakage audit <span className="font-mono normal-case text-fg-muted ml-1">{task}</span></span>} actions={<><Badge>{report.depth} audit</Badge><SeverityCounts findings={report.findings} /></>}>
      <div className="space-y-3">
        {report.findings.length === 0 ? <p className="text-xs text-fg-muted">No leakage indicators found by {report.checks_run.length} checks.</p> : (
          <table className="w-full text-xs">
            <thead><tr><th className="th">Severity</th><th className="th">Check</th><th className="th">Feature</th><th className="th">Detail</th><th className="th text-right">Statistic</th></tr></thead>
            <tbody>
              {report.findings.map((finding, index) => (
                <tr key={index}>
                  <td className="td"><StatusBadge status={finding.severity} pulse={false} /></td>
                  <td className="td font-mono">{finding.check}</td>
                  <td className="td font-mono">{finding.feature ?? "—"}</td>
                  <td className="td text-fg-muted">{finding.detail}</td>
                  <td className="td num text-right">{fmtMetric(finding.statistic, 3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="label mr-1">Excluded features</span>
          {report.excluded_features.length ? report.excluded_features.map((f) => <Badge key={f} tone="bad"><span className="font-mono">{f}</span></Badge>) : <span className="text-fg-faint">none</span>}
        </div>
        <div className="flex flex-wrap items-center gap-1 text-xs">
          <span className="label mr-1">Checks run</span>
          {report.checks_run.map((check) => <Badge key={check}>{humanize(check).toLowerCase()}</Badge>)}
        </div>
      </div>
    </Card>
  );
}

export function NoEvaluations({ running }: { running: boolean }) {
  return (
    <div className="card">
      <Empty title="No evaluation or review yet">{running ? "Evaluation and adversarial review run after the experiments finish. Results appear here automatically." : "This run did not produce an evaluation report."}</Empty>
    </div>
  );
}
