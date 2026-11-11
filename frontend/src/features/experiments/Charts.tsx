import type { Data } from "plotly.js";
import { Plot } from "../../components/Plot";
import { SERIES } from "../../components/plotTheme";
import { Card, Empty, SimulatedBadge } from "../../components/ui";
import type { EvaluationReport, Experiment } from "../../types/api";
import { bestRun, metricLabel, metricOf } from "./helpers";

const SAMPLER_COLOUR: Record<string, string> = { tpe: SERIES[0], random: SERIES[1] };

function anySimulated(experiments: Experiment[]): boolean {
  return experiments.some((e) => e.runs.some((r) => r.simulated));
}

/** Test metric per model. Uses the evaluator's comparison (with CIs) when present, else best runs. */
export function ModelComparisonChart({ experiments, evaluation, metric }: { experiments: Experiment[]; evaluation: EvaluationReport | undefined; metric: string }) {
  const simulated = anySimulated(experiments);
  let labels: string[] = [];
  let values: number[] = [];
  let colours: string[] = [];
  let deltas: { label: string; delta: number; low: number | null; high: number | null; significant: boolean | null }[] = [];
  if (evaluation && evaluation.comparisons.length) {
    labels = evaluation.comparisons.map((c) => c.experiment_key);
    values = evaluation.comparisons.map((c) => c.test_metric);
    colours = evaluation.comparisons.map((c) => (c.experiment_key === evaluation.selected_key ? "#5b9cf5" : c.experiment_key === evaluation.baseline_key ? "#6b7584" : "#3d5f8f"));
    deltas = evaluation.comparisons
      .filter((c) => c.delta_vs_baseline !== null)
      .map((c) => ({ label: c.experiment_key, delta: c.delta_vs_baseline!, low: c.ci_low, high: c.ci_high, significant: c.significant }));
  } else {
    for (const experiment of experiments.filter((e) => e.kind !== "replication")) {
      const run = bestRun(experiment, metric);
      const value = run ? metricOf(run, "test", metric) : null;
      if (value === null) continue;
      labels.push(experiment.key);
      values.push(value);
      colours.push(experiment.kind === "baseline" ? "#6b7584" : "#3d5f8f");
    }
  }
  if (!labels.length) {
    return <Card title="Model comparison"><Empty title="No finished experiments">The comparison appears once at least one experiment run has reported metrics.</Empty></Card>;
  }
  const bars: Data[] = [{ type: "bar", x: labels, y: values, marker: { color: colours }, hovertemplate: `%{x}<br>test ${metricLabel(metric)} %{y:.4f}<extra></extra>` }];
  const deltaTrace: Data[] = [
    {
      type: "scatter",
      mode: "markers",
      x: deltas.map((d) => d.delta),
      y: deltas.map((d) => d.label),
      marker: { color: deltas.map((d) => (d.significant ? (d.delta > 0 ? "#4cb782" : "#e0635d") : "#9aa4b2")), size: 9 },
      error_x: {
        type: "data",
        symmetric: false,
        array: deltas.map((d) => (d.high !== null ? d.high - d.delta : 0)),
        arrayminus: deltas.map((d) => (d.low !== null ? d.delta - d.low : 0)),
        color: "#6b7584",
        thickness: 1.25,
        width: 4,
      },
      hovertemplate: "%{y}<br>Δ %{x:.4f}<extra></extra>",
    },
  ];
  return (
    <div className="grid xl:grid-cols-2 gap-5">
      <Card title={`Test ${metricLabel(metric)} by model`} actions={simulated ? <SimulatedBadge label="Includes simulated runs" /> : undefined}>
        <Plot data={bars} layout={{ yaxis: { title: { text: `test ${metricLabel(metric)}` }, rangemode: "tozero" }, xaxis: { tickangle: -30 }, showlegend: false, margin: { b: 110 } }} height={360} />
        <p className="text-2xs text-fg-faint mt-1">
          {evaluation ? `From the evaluation report (${evaluation.design.replace(/_/g, " ")}, n=${evaluation.n_splits}). Highlighted: selected model; grey: baseline.` : "Best run of each experiment by validation metric. No evaluation report yet."}
        </p>
      </Card>
      <Card title={`Difference vs baseline (${metricLabel(metric)})`}>
        {deltas.length ? (
          <>
            <Plot data={deltaTrace} layout={{ xaxis: { title: { text: "Δ vs baseline, with confidence interval" }, zeroline: true }, yaxis: { automargin: true }, showlegend: false, shapes: [{ type: "line", x0: 0, x1: 0, yref: "paper", y0: 0, y1: 1, line: { color: "#6b7584", width: 1, dash: "dot" } }], margin: { l: 190 } }} height={360} />
            <p className="text-2xs text-fg-faint mt-1">Green/red: interval excludes zero. Grey: not significant. {evaluation?.comparisons.find((c) => c.ci_method)?.ci_method}</p>
          </>
        ) : (
          <Empty title="No paired differences yet">Confidence intervals against the baseline are computed by the evaluation task.</Empty>
        )}
      </Card>
    </div>
  );
}

/** Best-so-far curves per sampler and the per-trial validation scores behind them. */
export function SearchCharts({ experiments, metric }: { experiments: Experiment[]; metric: string }) {
  const searches = experiments.filter((e) => Array.isArray(e.search?.best_so_far) && e.search.best_so_far!.length > 0);
  if (!searches.length) {
    return <Card title="Hyperparameter search"><Empty title="No search history">Best-so-far curves appear when an optimisation experiment has completed trials.</Empty></Card>;
  }
  const colourOf = (e: Experiment, index: number) => SAMPLER_COLOUR[e.search.sampler ?? ""] ?? SERIES[(index + 2) % SERIES.length];
  const nameOf = (e: Experiment) => `${e.search.sampler ?? "search"}${searches.filter((s) => s.search.sampler === e.search.sampler).length > 1 ? ` · ${e.key}` : ""}`;
  const curves: Data[] = searches.map((e, index) => ({
    type: "scatter",
    mode: "lines+markers",
    name: nameOf(e),
    x: e.search.best_so_far!.map((_, i) => i + 1),
    y: e.search.best_so_far!,
    line: { shape: "hv", color: colourOf(e, index), width: 2, dash: index % 2 ? "dot" : "solid" },
    marker: { size: 5 },
    hovertemplate: `${e.key}<br>trial %{x}<br>best %{y:.4f}<extra></extra>`,
  }));
  const trials: Data[] = searches.map((e, index) => {
    const runs = e.runs.filter((r) => r.trial_number !== null && metricOf(r, "val", metric) !== null);
    return {
      type: "scatter",
      mode: "markers",
      name: nameOf(e),
      x: runs.map((r) => (r.trial_number ?? 0) + 1),
      y: runs.map((r) => metricOf(r, "val", metric)),
      text: runs.map((r) => JSON.stringify((r.config as { params?: unknown }).params ?? {})),
      marker: { color: colourOf(e, index), size: 8, opacity: 0.85 },
      hovertemplate: "trial %{x}<br>val %{y:.4f}<br>%{text}<extra></extra>",
    };
  });
  const searchMetric = searches[0].search.metric ?? metric;
  return (
    <div className="grid xl:grid-cols-2 gap-5">
      <Card title="Search progress: best so far" actions={anySimulated(searches) ? <SimulatedBadge /> : undefined}>
        <Plot data={curves} layout={{ xaxis: { title: { text: "trial" }, dtick: 1 }, yaxis: { title: { text: `best validation ${metricLabel(searchMetric)}` } }, legend: { orientation: "h", y: 1.12 } }} height={320} />
        <p className="text-2xs text-fg-faint mt-1">
          Curves that coincide are drawn solid and dotted so both stay visible.{" "}
          {searches.map((e) => `${e.key}: ${e.search.n_trials ?? e.search.best_so_far!.length} trials, seed ${e.search.seed ?? "—"}${e.search.warm_start ? ", warm-started" : ""}`).join(" · ")}
        </p>
      </Card>
      <Card title="Per-trial validation score">
        <Plot data={trials} layout={{ xaxis: { title: { text: "trial" }, dtick: 1 }, yaxis: { title: { text: `validation ${metricLabel(metric)}` } }, legend: { orientation: "h", y: 1.12 } }} height={320} />
        <p className="text-2xs text-fg-faint mt-1">Hover a point for the sampled hyperparameters.</p>
      </Card>
    </div>
  );
}

/** Distribution of the test metric across train/test partitions for replicated models. */
export function ReplicationChart({ experiments, metric }: { experiments: Experiment[]; metric: string }) {
  const reps = experiments.filter((e) => e.kind === "replication");
  const traces: Data[] = reps
    .map((e) => ({ e, values: e.runs.filter((r) => r.status === "succeeded").map((r) => metricOf(r, "test", metric)).filter((v): v is number => v !== null) }))
    .filter(({ values }) => values.length > 0)
    .map(({ e, values }) => ({
      type: "box",
      name: e.search.source ?? e.key,
      y: values,
      boxpoints: "all",
      jitter: 0.35,
      pointpos: 0,
      marker: { size: 5, color: "#8bbaf9" },
      line: { color: "#5b9cf5", width: 1.25 },
      fillcolor: "rgba(91,156,245,0.12)",
      hovertemplate: `${e.key}<br>test %{y:.4f}<extra></extra>`,
    }));
  if (!traces.length) {
    return <Card title="Replication spread"><Empty title="No replications">When the reviewer requests replication, each model is re-run over several partitions and the spread is shown here.</Empty></Card>;
  }
  return (
    <Card title={`Replication spread: test ${metricLabel(metric)} across partitions`} actions={anySimulated(reps) ? <SimulatedBadge /> : undefined}>
      <Plot data={traces} layout={{ showlegend: false, yaxis: { title: { text: `test ${metricLabel(metric)}` } }, xaxis: { tickangle: -25 }, margin: { b: 110 } }} height={360} />
      <p className="text-2xs text-fg-faint mt-1">Each point is one run on a different split seed. Boxes show quartiles of the completed runs only.</p>
    </Card>
  );
}
