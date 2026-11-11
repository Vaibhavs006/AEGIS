import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useRunContext } from "../features/RunContext";
import { fmtDateTime, fmtDuration, humanize, secondsBetween, shortId, taskProgress } from "../services/format";
import type { Run } from "../types/api";
import { RunControls } from "./RunControls";
import { Empty, ErrorState, LiveDot, Loading, ProgressBar, ProvenanceBadges, StatusBadge } from "./ui";

function runLabel(run: Run): string {
  return `${run.project_name ?? "Untitled project"} · ${shortId(run.id)} · ${run.status}`;
}

/** Run selector, status, progress and controls shown above every run-scoped page. */
export function RunBar() {
  const { run, runs, runId, selectRun, stream, live } = useRunContext();
  if (!runId) return null;
  const progress = taskProgress(run?.task_counts);
  const counts = run?.task_counts ?? {};
  const attention = (["running", "retrying", "blocked", "failed"] as const).filter((s) => counts[s]);
  return (
    <div className="card px-4 py-3 mb-5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
        <label className="flex items-center gap-2 min-w-0">
          <span className="label shrink-0">Run</span>
          <select className="input !w-auto max-w-[22rem] !py-1 text-xs" value={runId} onChange={(e) => selectRun(e.target.value)} aria-label="Select run">
            {!runs.some((r) => r.id === runId) && <option value={runId}>{shortId(runId)}</option>}
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {runLabel(r)}
              </option>
            ))}
          </select>
        </label>
        {run && (
          <>
            <StatusBadge status={run.status} />
            <ProvenanceBadges provider={run.config.provider} executor={run.config.executor} synthetic={!!run.config.dataset && "preset" in (run.config.dataset as object)} />
            <span className="text-xs text-fg-muted">
              Routing <span className="text-fg">{run.config.routing ?? "—"}</span>
            </span>
            <span className="text-xs text-fg-muted">
              Started <span className="text-fg num">{fmtDateTime(run.started_at ?? run.created_at)}</span>
            </span>
            <span className="text-xs text-fg-muted">
              Elapsed <span className="text-fg num">{fmtDuration(run.usage.wall_seconds ?? secondsBetween(run.started_at, run.finished_at))}</span>
            </span>
            <span className="ml-auto flex items-center gap-3">
              {live && <LiveDot state={stream.state === "idle" ? "connecting" : stream.state} />}
              <RunControls run={run} />
            </span>
          </>
        )}
      </div>
      {run && (
        <div className="mt-3 flex items-center gap-3">
          <div className="flex-1">
            <ProgressBar fraction={progress.fraction} tone={run.status === "failed" ? "bad" : run.status === "succeeded" ? "ok" : run.status === "paused" ? "warn" : "accent"} active={run.status === "running"} />
          </div>
          <span className="text-xs text-fg-muted num whitespace-nowrap">
            {progress.done}/{progress.total} tasks
          </span>
          {attention.map((status) => (
            <span key={status} className="text-2xs text-fg-muted whitespace-nowrap hidden sm:inline">
              <span className={status === "failed" ? "text-bad" : status === "running" ? "text-accent-strong" : "text-warn"}>{counts[status]}</span> {humanize(status).toLowerCase()}
            </span>
          ))}
        </div>
      )}
      {run?.error && <p className="mt-2.5 text-xs text-bad break-words">Run error: {run.error}</p>}
      {run?.status === "paused" && <p className="mt-2.5 text-xs text-warn">Paused at a checkpoint. Resume to continue, or decide any pending approval in the Workflow view.</p>}
    </div>
  );
}

/** Wraps a run-scoped page: handles "no runs yet", loading and API failure before rendering. */
export function RunScope({ children }: { children: (runId: string, run: Run | undefined) => ReactNode }) {
  const { runId, run, runsLoading, runsError } = useRunContext();
  if (!runId) {
    if (runsLoading) return <Loading label="Loading runs" />;
    if (runsError) return <ErrorState error={runsError} />;
    return (
      <div className="card">
        <Empty title="No research runs yet" action={<Link className="btn btn-primary" to="/workspace">Open research workspace</Link>}>
          Create a project and launch a run in the research workspace. This view fills in as soon as a run exists.
        </Empty>
      </div>
    );
  }
  return (
    <>
      <RunBar />
      {children(runId, run)}
    </>
  );
}
