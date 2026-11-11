import type { EvaluationEntry, EvaluationReport, Experiment, ExperimentRun, LeakageReport, ReviewReport } from "../../types/api";

export const KIND_ORDER = ["baseline", "candidate", "optimization", "replication"];

export const METRIC_LABEL: Record<string, string> = {
  pr_auc: "PR-AUC", roc_auc: "ROC-AUC", f1: "F1", precision: "Precision", recall: "Recall",
  balanced_accuracy: "Balanced acc.", mcc: "MCC", brier: "Brier", n: "Rows", positives: "Positives",
};

export const metricLabel = (key: string) => METRIC_LABEL[key] ?? key;

export function metricOf(run: ExperimentRun, split: "train" | "val" | "test", metric: string): number | null {
  const value = run.metrics?.[split]?.[metric];
  return typeof value === "number" ? value : null;
}

/** The successful run with the highest validation value of the selection metric. */
export function bestRun(experiment: Experiment, metric: string): ExperimentRun | null {
  let best: ExperimentRun | null = null;
  let bestValue = Number.NEGATIVE_INFINITY;
  for (const run of experiment.runs) {
    if (run.status !== "succeeded") continue;
    const value = metricOf(run, "val", metric);
    if (value !== null && value > bestValue) {
      best = run;
      bestValue = value;
    }
  }
  return best ?? experiment.runs.find((r) => r.status === "succeeded") ?? null;
}

export function meanStd(values: number[]): { mean: number; std: number | null; n: number } | null {
  if (!values.length) return null;
  const mean = values.reduce((a, b) => a + b, 0) / values.length;
  if (values.length < 2) return { mean, std: null, n: values.length };
  const variance = values.reduce((a, b) => a + (b - mean) ** 2, 0) / (values.length - 1);
  return { mean, std: Math.sqrt(variance), n: values.length };
}

export interface ExperimentGroup {
  generation: number;
  kind: string;
  experiments: Experiment[];
}

export function groupExperiments(experiments: Experiment[]): ExperimentGroup[] {
  const groups = new Map<string, ExperimentGroup>();
  for (const experiment of experiments) {
    const key = `${experiment.generation}|${experiment.kind}`;
    const group = groups.get(key) ?? { generation: experiment.generation, kind: experiment.kind, experiments: [] };
    group.experiments.push(experiment);
    groups.set(key, group);
  }
  const rank = (kind: string) => (KIND_ORDER.indexOf(kind) === -1 ? KIND_ORDER.length : KIND_ORDER.indexOf(kind));
  return [...groups.values()].sort((a, b) => a.generation - b.generation || rank(a.kind) - rank(b.kind));
}

export interface ClassifiedEvaluations {
  evaluations: { task: string; report: EvaluationReport }[];
  reviews: { task: string; report: ReviewReport }[];
  leakage: { task: string; report: LeakageReport }[];
}

/** Sort task results into evaluation reports, review reports and leakage audits by their shape. */
export function classifyEvaluations(entries: EvaluationEntry[]): ClassifiedEvaluations {
  const out: ClassifiedEvaluations = { evaluations: [], reviews: [], leakage: [] };
  for (const entry of entries) {
    const result = entry.result as Record<string, unknown> | null;
    if (!result) continue;
    if (Array.isArray(result.comparisons)) out.evaluations.push({ task: entry.task, report: result as unknown as EvaluationReport });
    else if (typeof result.verdict === "string") out.reviews.push({ task: entry.task, report: result as unknown as ReviewReport });
    else if (Array.isArray(result.findings) && "depth" in result) out.leakage.push({ task: entry.task, report: result as unknown as LeakageReport });
  }
  return out;
}
