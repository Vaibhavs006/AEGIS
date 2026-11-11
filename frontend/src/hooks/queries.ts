import { useQuery } from "@tanstack/react-query";
import { api } from "../services/api";
import type { Run } from "../types/api";

export const isActive = (status: string | undefined | null) => status === "running" || status === "paused" || status === "pending";
export const isRunning = (status: string | undefined | null) => status === "running" || status === "pending";

const FAST = 4000;
const SLOW = 20000;

export const useHealth = () => useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: SLOW, retry: 0 });
export const useSystem = () => useQuery({ queryKey: ["system"], queryFn: api.system, staleTime: 60_000 });
export const useOverview = () =>
  useQuery({
    queryKey: ["overview"],
    queryFn: api.overview,
    refetchInterval: (q) => ((q.state.data?.workflows.running ?? 0) + (q.state.data?.workflows.pending ?? 0) > 0 ? FAST : SLOW),
  });
export const useRouting = () => useQuery({ queryKey: ["routing"], queryFn: api.routing });
export const useReliability = () => useQuery({ queryKey: ["reliability"], queryFn: api.reliability });
export const useDatasets = () => useQuery({ queryKey: ["datasets"], queryFn: api.datasets });

const anyRunning = (runs: (Run | null | undefined)[] | undefined) => !!runs?.some((r) => isRunning(r?.status));

export const useRuns = () =>
  useQuery({ queryKey: ["runs"], queryFn: () => api.runs(), refetchInterval: (q) => (anyRunning(q.state.data?.items) ? FAST : SLOW) });

export const useProjects = () =>
  useQuery({
    queryKey: ["projects"],
    queryFn: api.projects,
    refetchInterval: (q) => (anyRunning(q.state.data?.items.map((p) => p.latest_run)) ? FAST : SLOW),
  });

export const useProjectRuns = (projectId: string | null) =>
  useQuery({
    queryKey: ["projects", projectId, "runs"],
    queryFn: () => api.projectRuns(projectId!),
    enabled: !!projectId,
    refetchInterval: (q) => (anyRunning(q.state.data) ? FAST : false),
  });

/**
 * Run-scoped queries share the ["run", id, ...] prefix: the event stream invalidates the
 * whole prefix on every server event, and polling is only a fallback while a run is live.
 */
function runQuery<D>(runId: string | null, name: string, fn: (id: string) => Promise<D>, live: boolean) {
  return {
    queryKey: ["run", runId, name],
    queryFn: () => fn(runId!),
    enabled: !!runId,
    refetchInterval: live ? 8000 : (false as const),
  };
}

export const useRun = (runId: string | null) =>
  useQuery({
    queryKey: ["run", runId, "detail"],
    queryFn: () => api.run(runId!),
    enabled: !!runId,
    refetchInterval: (q) => (isRunning(q.state.data?.status) ? FAST : false),
  });
export const useTasks = (runId: string | null, live: boolean) => useQuery(runQuery(runId, "tasks", api.tasks, live));
export const useAgents = (runId: string | null, live: boolean) => useQuery(runQuery(runId, "agents", api.agents, live));
export const useExperiments = (runId: string | null, live: boolean) => useQuery(runQuery(runId, "experiments", api.experiments, live));
export const useEvidence = (runId: string | null, live: boolean) => useQuery(runQuery(runId, "evidence", api.evidence, live));
export const useApprovals = (runId: string | null, live: boolean) => useQuery(runQuery(runId, "approvals", api.approvals, live));
export const useAudit = (runId: string | null, live: boolean) => useQuery(runQuery(runId, "audit", api.audit, live));
export const useArtifacts = (runId: string | null, live: boolean, includeRuns = false) =>
  useQuery(runQuery(runId, includeRuns ? "artifacts-all" : "artifacts", (id) => api.artifacts(id, includeRuns), live));

export const useArtifactContent = (source: "generated" | "experiment", id: string | null) =>
  useQuery({ queryKey: ["artifact", source, id], queryFn: () => api.artifactContent(source, id!), enabled: !!id, staleTime: Infinity });

export const useBenchmarks = () =>
  useQuery({ queryKey: ["benchmarks"], queryFn: api.benchmarks, refetchInterval: (q) => (q.state.data?.running ? FAST : SLOW) });
export const useBenchmarkBatch = (id: string | null) =>
  useQuery({ queryKey: ["benchmarks", "batch", id], queryFn: () => api.benchmarkBatch(id!), enabled: !!id });
