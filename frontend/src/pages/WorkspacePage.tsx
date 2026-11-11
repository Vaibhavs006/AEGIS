import { useMemo, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { RunControls } from "../components/RunControls";
import { Badge, Card, Empty, InlineError, Notice, PageHeader, ProgressBar, ProvenanceBadges, Query, SimulatedBadge, Spinner, StatusBadge, Toggle, cx } from "../components/ui";
import { useDatasets, useProjectRuns, useProjects, useSystem } from "../hooks/queries";
import { api } from "../services/api";
import { fmtDateTime, fmtDuration, fmtNumber, fmtPercent, secondsBetween, shortId, taskProgress } from "../services/format";
import type { Dataset, Project, Run, RunCreate, RunFeatures } from "../types/api";

type Routing = NonNullable<RunCreate["routing"]>;

const BUDGET_FIELDS: { key: string; label: string; hint: string; min: number; max: number }[] = [
  { key: "max_hypotheses", label: "Hypotheses", hint: "Maximum hypotheses to test", min: 1, max: 12 },
  { key: "optuna_trials", label: "Optuna trials", hint: "Hyperparameter search trials per sampler", min: 1, max: 100 },
  { key: "replication_splits", label: "Replication splits", hint: "Train/test partitions per replicated model", min: 2, max: 20 },
  { key: "max_experiment_runs", label: "Max sandbox runs", hint: "Hard cap on experiment executions", min: 1, max: 500 },
];

const ROUTING: { key: Routing; label: string; hint: string }[] = [
  { key: "linucb", label: "LinUCB (learned)", hint: "Contextual bandit over verified outcomes; heuristic until enough feedback exists" },
  { key: "heuristic", label: "Heuristic", hint: "Smoothed historical reward, specialists preferred for complex tasks" },
  { key: "static", label: "Static", hint: "Fixed role-to-task mapping" },
];

const FEATURES: { key: keyof RunFeatures; label: string; hint: string }[] = [
  { key: "dynamic_agents", label: "Dynamic specialists", hint: "Commander may spawn bounded specialist agents" },
  { key: "memory", label: "Organisational memory", hint: "Retrieve and store lessons across runs" },
  { key: "review", label: "Adversarial review", hint: "Independent reviewer re-checks every claim" },
  { key: "adaptive_allocation", label: "Adaptive allocation", hint: "Commander allocates the sandbox budget by integer program" },
  { key: "single_agent", label: "Single-agent mode", hint: "One generalist performs every task (baseline configuration)" },
];

const DEFAULT_FEATURES: RunFeatures = { single_agent: false, dynamic_agents: true, memory: true, review: true, adaptive_allocation: true };

function NumberField({ label, hint, value, onChange, min, max }: { label: string; hint: string; value: string; onChange: (v: string) => void; min: number; max: number }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      <input className="input mt-1 num" type="number" inputMode="numeric" min={min} max={max} placeholder="default" value={value} onChange={(e) => onChange(e.target.value)} />
      <span className="block text-2xs text-fg-faint mt-1">{hint}</span>
    </label>
  );
}

function budgetFrom(values: Record<string, string>): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [key, raw] of Object.entries(values)) {
    const n = Number.parseInt(raw, 10);
    if (raw !== "" && Number.isFinite(n) && n > 0) out[key] = n;
  }
  return out;
}

// ------------------------------------------------------------------ dataset upload

function UploadDataset({ onUploaded }: { onUploaded: (dataset: Dataset) => void }) {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const upload = useMutation({
    mutationFn: () => api.uploadDataset(file!, target.trim(), name.trim() || undefined),
    onSuccess: (dataset) => {
      void queryClient.invalidateQueries({ queryKey: ["datasets"] });
      onUploaded(dataset);
      setFile(null);
      setTarget("");
      setName("");
    },
  });
  return (
    <div className="rounded border border-ink-700 bg-ink-850 p-3 space-y-2.5">
      <div className="grid sm:grid-cols-3 gap-2.5">
        <label className="block sm:col-span-3">
          <span className="label">CSV file</span>
          <input className="input mt-1 text-xs file:mr-3 file:rounded file:border-0 file:bg-ink-700 file:text-fg file:px-2.5 file:py-1 file:text-xs" type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <label className="block">
          <span className="label">Target column</span>
          <input className="input mt-1" placeholder="e.g. label" value={target} onChange={(e) => setTarget(e.target.value)} />
        </label>
        <label className="block sm:col-span-2">
          <span className="label">Dataset name (optional)</span>
          <input className="input mt-1" placeholder="Defaults to the file name" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
      </div>
      <div className="flex items-center gap-3">
        <button type="button" className="btn" disabled={!file || !target.trim() || upload.isPending} onClick={() => upload.mutate()}>
          {upload.isPending && <Spinner />} Upload and validate
        </button>
        <span className="text-2xs text-fg-faint">The target must be a binary 0/1 column. Contents are validated and stored read-only.</span>
      </div>
      <InlineError error={upload.error} />
    </div>
  );
}

// ------------------------------------------------------------------ new project

function NewProjectForm({ onCreated }: { onCreated: (project: Project) => void }) {
  const queryClient = useQueryClient();
  const datasets = useDatasets();
  const [name, setName] = useState("");
  const [objective, setObjective] = useState("");
  const [source, setSource] = useState<string>("preset:synthetic_imbalanced_leaky");
  const [showUpload, setShowUpload] = useState(false);
  const [budget, setBudget] = useState<Record<string, string>>({});
  const create = useMutation({
    mutationFn: () => {
      const [kind, value] = source.split(":", 2);
      return api.createProject({
        name: name.trim(),
        objective: objective.trim(),
        budget: budgetFrom(budget),
        dataset_preset: kind === "preset" ? value : null,
        dataset_id: kind === "dataset" ? value : null,
      });
    },
    onSuccess: (project) => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      void queryClient.invalidateQueries({ queryKey: ["overview"] });
      setName("");
      setObjective("");
      onCreated(project);
    },
  });
  const valid = name.trim().length >= 3 && objective.trim().length >= 20;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (valid) create.mutate();
  };
  const presets = Object.entries(datasets.data?.presets ?? {});
  const stored = datasets.data?.datasets ?? [];
  const selectedPreset = source.startsWith("preset:") ? datasets.data?.presets[source.slice(7)] : undefined;
  const selectedDataset = source.startsWith("dataset:") ? stored.find((d) => d.id === source.slice(8)) : undefined;

  return (
    <form onSubmit={submit} className="space-y-4">
      <label className="block">
        <span className="label">Project name</span>
        <input className="input mt-1" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} placeholder="Imbalanced classification study" />
      </label>
      <label className="block">
        <span className="label">Research objective</span>
        <textarea className="input mt-1 min-h-[96px] leading-relaxed" value={objective} maxLength={5000} onChange={(e) => setObjective(e.target.value)} placeholder="State what should be investigated, on which kind of data, and what counts as an improvement." />
        <span className={cx("block text-2xs mt-1", objective.trim().length > 0 && objective.trim().length < 20 ? "text-warn" : "text-fg-faint")}>At least 20 characters. The Commander turns this into a charter with measurable success criteria.</span>
      </label>

      <div>
        <div className="flex items-center justify-between">
          <span className="label">Dataset</span>
          <button type="button" className="text-2xs text-accent hover:underline" onClick={() => setShowUpload((v) => !v)}>
            {showUpload ? "Hide upload" : "Upload a CSV"}
          </button>
        </div>
        <select className="input mt-1" value={source} onChange={(e) => setSource(e.target.value)} disabled={datasets.isLoading}>
          <optgroup label="Synthetic presets (generated per run)">
            {presets.map(([key]) => (
              <option key={key} value={`preset:${key}`}>{key}</option>
            ))}
            {presets.length === 0 && <option value="preset:synthetic_imbalanced_leaky">synthetic_imbalanced_leaky</option>}
          </optgroup>
          {stored.length > 0 && (
            <optgroup label="Stored datasets">
              {stored.map((d) => (
                <option key={d.id} value={`dataset:${d.id}`}>{d.name} ({d.kind}, {fmtNumber(d.n_rows)} rows)</option>
              ))}
            </optgroup>
          )}
        </select>
        {datasets.isError && <InlineError error={datasets.error} />}
        {selectedPreset && (
          <p className="text-2xs text-fg-muted mt-1.5 flex flex-wrap items-center gap-1.5">
            <SimulatedBadge label="Synthetic data" title="Generated dataset" />
            {selectedPreset.leaky && <Badge tone="warn">Planted leak</Badge>}
            {selectedPreset.description} About {fmtNumber(selectedPreset.n_rows)} rows, {fmtPercent(selectedPreset.positive_rate)} positives.
          </p>
        )}
        {selectedDataset && (
          <p className="text-2xs text-fg-muted mt-1.5 flex flex-wrap items-center gap-1.5">
            {selectedDataset.kind === "synthetic" ? <SimulatedBadge label="Synthetic data" /> : <Badge>Uploaded</Badge>}
            Target <span className="font-mono text-fg">{selectedDataset.target}</span> · {fmtNumber(selectedDataset.n_rows)} rows · {fmtNumber(selectedDataset.n_features)} features · positive rate {fmtPercent(selectedDataset.profile?.positive_rate, 1)}
          </p>
        )}
        {showUpload && (
          <div className="mt-2.5">
            <UploadDataset onUploaded={(dataset) => { setSource(`dataset:${dataset.id}`); setShowUpload(false); }} />
          </div>
        )}
      </div>

      <div>
        <span className="label">Default budget for this project</span>
        <div className="grid grid-cols-2 gap-3 mt-1.5">
          {BUDGET_FIELDS.map((field) => (
            <NumberField key={field.key} label={field.label} hint={field.hint} min={field.min} max={field.max} value={budget[field.key] ?? ""} onChange={(v) => setBudget((prev) => ({ ...prev, [field.key]: v }))} />
          ))}
        </div>
        <p className="text-2xs text-fg-faint mt-1.5">Blank fields use the backend defaults. Each run can override these.</p>
      </div>

      <div className="flex items-center gap-3">
        <button className="btn btn-primary" type="submit" disabled={!valid || create.isPending}>
          {create.isPending && <Spinner />} Create project
        </button>
        {!valid && (name || objective) && <span className="text-2xs text-fg-faint">Name needs 3+ characters, objective 20+.</span>}
      </div>
      <InlineError error={create.error} />
    </form>
  );
}

// ------------------------------------------------------------------ launch

function LaunchPanel({ project }: { project: Project }) {
  const queryClient = useQueryClient();
  const system = useSystem();
  const [routing, setRouting] = useState<Routing>("linucb");
  const [features, setFeatures] = useState<RunFeatures>(DEFAULT_FEATURES);
  const [executor, setExecutor] = useState<"default" | "docker" | "mock">("default");
  const [budget, setBudget] = useState<Record<string, string>>({});
  const launch = useMutation({
    mutationFn: () => api.startRun(project.id, { routing, features, budget: budgetFrom(budget), ...(executor === "default" ? {} : { executor }) }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      void queryClient.invalidateQueries({ queryKey: ["overview"] });
    },
  });
  const sandboxDown = system.data && !system.data.sandbox.available;
  const effectiveExecutor = executor === "default" ? system.data?.executor : executor;
  return (
    <div className="space-y-4">
      <div className="grid md:grid-cols-2 gap-5">
        <div>
          <span className="label">Routing strategy</span>
          <div className="mt-1.5 space-y-1.5">
            {ROUTING.map((option) => (
              <label key={option.key} className={cx("flex items-start gap-2.5 rounded border px-3 py-2 cursor-pointer", routing === option.key ? "border-accent/60 bg-accent/5" : "border-ink-700 hover:border-ink-600")}>
                <input type="radio" name="routing" className="mt-0.5 accent-[#5b9cf5]" checked={routing === option.key} onChange={() => setRouting(option.key)} />
                <span>
                  <span className="block text-xs text-fg">{option.label}</span>
                  <span className="block text-2xs text-fg-faint">{option.hint}</span>
                </span>
              </label>
            ))}
          </div>
        </div>
        <div>
          <span className="label">Capabilities</span>
          <div className="mt-2 space-y-2.5">
            {FEATURES.map((feature) => (
              <Toggle key={feature.key} label={feature.label} hint={feature.hint} checked={features[feature.key]} onChange={(value) => setFeatures((prev) => ({ ...prev, [feature.key]: value }))} />
            ))}
          </div>
        </div>
      </div>

      <div>
        <span className="label">Budget overrides for this run</span>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mt-1.5">
          {BUDGET_FIELDS.map((field) => (
            <label key={field.key} className="block">
              <span className="text-2xs text-fg-muted">{field.label}</span>
              <input className="input mt-1 num" type="number" min={field.min} max={field.max} placeholder={project.budget[field.key] !== undefined ? String(project.budget[field.key]) : "default"} value={budget[field.key] ?? ""} onChange={(e) => setBudget((prev) => ({ ...prev, [field.key]: e.target.value }))} />
            </label>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-4">
        <label className="block">
          <span className="label">Executor</span>
          <select className="input mt-1 !w-auto" value={executor} onChange={(e) => setExecutor(e.target.value as typeof executor)}>
            <option value="default">Server default{system.data ? ` (${system.data.executor})` : ""}</option>
            <option value="docker">docker — real sandboxed execution</option>
            <option value="mock">mock — simulated metrics, fast</option>
          </select>
        </label>
        <button className="btn btn-primary" disabled={launch.isPending} onClick={() => launch.mutate()}>
          {launch.isPending && <Spinner />} Launch run
        </button>
        {launch.isSuccess && (
          <Link className="text-xs text-accent hover:underline" to={`/workflow?run=${launch.data.id}`}>
            Run {shortId(launch.data.id)} started — open live workflow
          </Link>
        )}
      </div>
      {effectiveExecutor === "mock" && <Notice tone="warn" title="Simulated execution">With the mock executor no experiment code runs; every metric of this run is simulated and will be labelled as such.</Notice>}
      {effectiveExecutor === "docker" && sandboxDown && <Notice tone="warn" title="Sandbox unavailable">{system.data?.sandbox.detail}. A Docker run cannot execute experiments until the sandbox is available.</Notice>}
      {system.data?.llm_provider === "mock" && <p className="text-2xs text-fg-faint">The server's LLM provider is <span className="text-warn">mock</span>: agent reasoning is rule-based and token counts are estimates.</p>}
      <InlineError error={launch.error} />
    </div>
  );
}

// ------------------------------------------------------------------ runs of a project

function RunRow({ run }: { run: Run }) {
  const progress = taskProgress(run.task_counts);
  const counts = run.task_counts;
  return (
    <tr className="hover:bg-ink-850">
      <td className="td">
        <Link className="font-mono text-accent hover:underline" to={`/workflow?run=${run.id}`}>{shortId(run.id)}</Link>
        <div className="mt-1 flex flex-wrap gap-1"><ProvenanceBadges provider={run.config.provider} executor={run.config.executor} /></div>
      </td>
      <td className="td"><StatusBadge status={run.status} /></td>
      <td className="td min-w-[180px]">
        <ProgressBar fraction={progress.fraction} tone={run.status === "failed" ? "bad" : run.status === "succeeded" ? "ok" : run.status === "paused" ? "warn" : "accent"} active={run.status === "running"} />
        <div className="text-2xs text-fg-muted mt-1 num">
          {progress.done}/{progress.total} tasks
          {counts.running ? ` · ${counts.running} running` : ""}
          {counts.retrying ? ` · ${counts.retrying} retrying` : ""}
          {counts.blocked ? ` · ${counts.blocked} blocked` : ""}
          {counts.failed ? ` · ${counts.failed} failed` : ""}
        </div>
      </td>
      <td className="td text-fg-muted">{run.config.routing ?? "—"}</td>
      <td className="td text-fg-muted max-w-xs">
        {run.error ? <span className="text-bad">{run.error}</span> : (run.summary.headline ?? <span className="text-fg-faint">—</span>)}
      </td>
      <td className="td num text-fg-muted whitespace-nowrap">{fmtDateTime(run.created_at)}</td>
      <td className="td num text-fg-muted text-right whitespace-nowrap">{fmtDuration(run.usage.wall_seconds ?? secondsBetween(run.started_at, run.finished_at))}</td>
      <td className="td"><RunControls run={run} compact /></td>
    </tr>
  );
}

function ProjectRuns({ project }: { project: Project }) {
  const runs = useProjectRuns(project.id);
  return (
    <Query query={runs} loadingLabel="Loading runs">
      {(items) =>
        items.length === 0 ? (
          <Empty title="No runs for this project">Configure a run above and launch it.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr>
                  <th className="th">Run</th>
                  <th className="th">Status</th>
                  <th className="th">Progress</th>
                  <th className="th">Routing</th>
                  <th className="th">Headline</th>
                  <th className="th">Created</th>
                  <th className="th text-right">Wall time</th>
                  <th className="th">Controls</th>
                </tr>
              </thead>
              <tbody>{items.map((run) => <RunRow key={run.id} run={run} />)}</tbody>
            </table>
          </div>
        )
      }
    </Query>
  );
}

// ------------------------------------------------------------------ page

export default function WorkspacePage() {
  const projects = useProjects();
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const items = useMemo(() => projects.data?.items ?? [], [projects.data]);
  const project = items.find((p) => p.id === selected) ?? items[0];
  const showForm = creating || (projects.isSuccess && items.length === 0);

  return (
    <>
      <PageHeader
        title="Research workspace"
        subtitle="Define a research objective, choose data and budgets, and launch autonomous runs. Runs can be paused, resumed and cancelled at checkpoints."
        actions={!showForm && <button className="btn btn-primary" onClick={() => setCreating(true)}>New project</button>}
      />
      <div className="grid xl:grid-cols-[320px_minmax(0,1fr)] gap-5 items-start">
        <Card title="Projects" bodyClass="p-0" actions={<span className="text-2xs text-fg-faint num">{projects.data?.total ?? ""}</span>}>
          <Query query={projects} loadingLabel="Loading projects">
            {() =>
              items.length === 0 ? (
                <Empty title="No projects yet">Create the first project with the form.</Empty>
              ) : (
                <ul className="max-h-[70vh] overflow-y-auto">
                  {items.map((p) => (
                    <li key={p.id}>
                      <button onClick={() => { setSelected(p.id); setCreating(false); }} className={cx("w-full text-left px-4 py-3 border-b border-ink-800 border-l-2 hover:bg-ink-850", !showForm && project?.id === p.id ? "border-l-accent bg-ink-850" : "border-l-transparent")}>
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-medium text-fg truncate">{p.name}</span>
                          {p.latest_run ? <StatusBadge status={p.latest_run.status} /> : <Badge>no runs</Badge>}
                        </div>
                        <p className="text-2xs text-fg-muted mt-1 line-clamp-2">{p.objective}</p>
                        <div className="flex items-center gap-2 mt-1.5 text-2xs text-fg-faint">
                          <span className="num">{p.run_count} run{p.run_count === 1 ? "" : "s"}</span>
                          <span>·</span>
                          <span className="num">{fmtDateTime(p.created_at)}</span>
                          {p.is_demo && <SimulatedBadge label="Demo" />}
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              )
            }
          </Query>
        </Card>

        <div className="space-y-5 min-w-0">
          {showForm ? (
            <Card title="New project" actions={items.length > 0 && <button className="btn" onClick={() => setCreating(false)}>Cancel</button>}>
              <NewProjectForm onCreated={(p) => { setSelected(p.id); setCreating(false); }} />
            </Card>
          ) : project ? (
            <>
              <Card title={project.name} actions={<>{project.is_demo && <SimulatedBadge label="Demo project" />}<span className="font-mono text-2xs text-fg-faint">{shortId(project.id)}</span></>}>
                <p className="text-xs text-fg-muted leading-relaxed">{project.objective}</p>
                <div className="flex flex-wrap gap-x-6 gap-y-1.5 mt-3 text-xs text-fg-muted">
                  <span>Dataset <span className="text-fg font-mono">{typeof project.constraints.dataset_preset === "string" ? project.constraints.dataset_preset : project.dataset_id ? `stored ${shortId(project.dataset_id)}` : "server default"}</span></span>
                  {typeof project.constraints.dataset_preset === "string" && <SimulatedBadge label="Synthetic data" />}
                  {Object.entries(project.budget).map(([key, value]) => (
                    <span key={key}>{key} <span className="text-fg num">{String(value)}</span></span>
                  ))}
                </div>
              </Card>
              <Card title="Launch a run" key={`launch-${project.id}`}>
                <LaunchPanel project={project} />
              </Card>
              <Card title="Runs" bodyClass="p-0">
                <ProjectRuns project={project} />
              </Card>
            </>
          ) : null}
        </div>
      </div>
    </>
  );
}
