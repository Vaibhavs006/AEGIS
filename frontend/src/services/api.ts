import type * as T from "../types/api";

export const API_BASE: string = (import.meta.env.VITE_API_BASE ?? "/api/v1").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

/** Turn the backend's `{error, detail}` body into one readable line. */
export function errorMessage(status: number, body: unknown): string {
  if (body && typeof body === "object") {
    const { error, detail } = body as { error?: unknown; detail?: unknown };
    if (typeof detail === "string" && detail) return detail;
    if (Array.isArray(detail) && detail.length) {
      return detail
        .map((d) => {
          if (d && typeof d === "object" && "msg" in d) {
            const loc = Array.isArray((d as { loc?: unknown[] }).loc) ? (d as { loc: unknown[] }).loc.slice(1).join(".") : "";
            return loc ? `${loc}: ${String((d as { msg: unknown }).msg)}` : String((d as { msg: unknown }).msg);
          }
          return String(d);
        })
        .join("; ");
    }
    if (typeof error === "string" && error) return error;
  }
  return `Request failed (HTTP ${status})`;
}

async function request<R>(path: string, init?: RequestInit): Promise<R> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, init);
  } catch {
    throw new ApiError(0, "Cannot reach the AEGIS API. Is the backend running?", null);
  }
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) throw new ApiError(response.status, errorMessage(response.status, body), body);
  return body as R;
}

const get = <R>(path: string) => request<R>(path);
const post = <R>(path: string, body?: unknown) =>
  request<R>(path, {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const out = search.toString();
  return out ? `?${out}` : "";
}

/** Absolute-enough URL for a download link returned by the API (`/api/v1/...`). */
export function downloadUrl(apiPath: string): string {
  return apiPath.startsWith("/api/v1") ? `${API_BASE}${apiPath.slice("/api/v1".length)}` : apiPath;
}

export const api = {
  health: () => get<T.Health>("/health"),
  overview: () => get<T.Overview>("/overview"),
  system: () => get<T.SystemInfo>("/system"),
  routing: () => get<T.RoutingState>("/routing"),
  reliability: () => get<T.AgentReliability[]>("/agents/reliability"),
  datasets: () => get<T.DatasetsOut>("/datasets"),
  uploadDataset: (file: File, target: string, name?: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("target", target);
    if (name) form.append("name", name);
    return request<T.Dataset>("/datasets/upload", { method: "POST", body: form });
  },
  memory: (params: { query?: string; kind?: string; include_archived?: boolean; limit?: number; offset?: number }) =>
    get<T.MemoryOut>(`/memory${qs(params)}`),

  projects: () => get<T.Page<T.Project>>("/projects?limit=100"),
  createProject: (body: T.ProjectCreate) => post<T.Project>("/projects", body),
  projectRuns: (id: string) => get<T.Run[]>(`/projects/${id}/runs`),
  startRun: (projectId: string, body: T.RunCreate) => post<T.Run>(`/projects/${projectId}/runs`, body),

  runs: (status?: string) => get<T.Page<T.Run>>(`/runs${qs({ status, limit: 100 })}`),
  run: (id: string) => get<T.Run>(`/runs/${id}`),
  controlRun: (id: string, action: "pause" | "resume" | "cancel") => post<T.Run>(`/runs/${id}/${action}`),
  tasks: (id: string) => get<T.TaskGraph>(`/runs/${id}/tasks`),
  agents: (id: string) => get<T.AgentsOut>(`/runs/${id}/agents?message_limit=200`),
  eventHistory: (id: string, after = 0) =>
    get<{ events: T.RunEvent[] }>(`/runs/${id}/events/history${qs({ after, limit: 2000 })}`),
  experiments: (id: string) => get<T.ExperimentsOut>(`/runs/${id}/experiments`),
  artifacts: (id: string, includeRuns = false) =>
    get<T.Artifact[]>(`/runs/${id}/artifacts${qs({ include_runs: includeRuns || undefined })}`),
  evidence: (id: string) => get<T.EvidenceOut>(`/runs/${id}/evidence`),
  approvals: (id: string) => get<T.Approval[]>(`/runs/${id}/approvals`),
  decideApproval: (id: string, approve: boolean) =>
    post<{ id: string; status: string }>(`/approvals/${id}/decision`, { approve, decided_by: "operator" }),
  audit: (id: string) => get<T.AuditEntry[]>(`/runs/${id}/audit`),
  artifactContent: (source: "generated" | "experiment", id: string) =>
    get<T.ArtifactContent>(`/artifacts/${source}/${id}/content`),

  benchmarks: () => get<T.BenchmarksOut>("/benchmarks"),
  benchmarkBatch: (id: string) => get<T.BenchmarkBatchDetail>(`/benchmarks/batches/${encodeURIComponent(id)}`),
  startBenchmark: (body: { seeds: number[]; configurations?: string[]; categories?: string[] }) =>
    post<{ started: boolean; pid: number; log: string; seeds: number[] }>("/benchmarks/runs", body),
};

export const eventsUrl = (runId: string, after = 0) => `${API_BASE}/runs/${runId}/events${qs({ after: after || undefined })}`;
