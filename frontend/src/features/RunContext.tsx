import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { isActive, useRun, useRuns } from "../hooks/queries";
import { useRunEventStream, type RunEventStream } from "../hooks/useRunEvents";
import type { Run } from "../types/api";

interface RunContextValue {
  runId: string | null;
  run: Run | undefined;
  runs: Run[];
  runsLoading: boolean;
  runsError: unknown;
  /** True while the selected run can still change (running, paused or pending). */
  live: boolean;
  stream: RunEventStream;
  selectRun: (id: string) => void;
}

const Context = createContext<RunContextValue | null>(null);
const STORAGE_KEY = "aegis.run";

function remembered(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

/** Selected run: `?run=` in the URL, else the last one viewed, else the newest run. */
export function RunProvider({ children }: { children: ReactNode }) {
  const [params, setParams] = useSearchParams();
  const runsQuery = useRuns();
  const runs = useMemo(() => runsQuery.data?.items ?? [], [runsQuery.data]);
  const fromUrl = params.get("run");
  const stored = remembered();
  const runId = fromUrl ?? (stored && runs.some((r) => r.id === stored) ? stored : (runs[0]?.id ?? null));
  const detail = useRun(runId);
  const run = detail.data ?? runs.find((r) => r.id === runId);
  const stream = useRunEventStream(runId);

  useEffect(() => {
    if (!runId) return;
    try {
      localStorage.setItem(STORAGE_KEY, runId);
    } catch {
      // Storage can be unavailable; selection then lives in the URL only.
    }
  }, [runId]);

  const selectRun = useCallback(
    (id: string) => {
      setParams((prev) => {
        const next = new URLSearchParams(prev);
        next.set("run", id);
        return next;
      });
    },
    [setParams],
  );

  const value = useMemo<RunContextValue>(
    () => ({ runId, run, runs, runsLoading: runsQuery.isLoading, runsError: runsQuery.error, live: isActive(run?.status), stream, selectRun }),
    [runId, run, runs, runsQuery.isLoading, runsQuery.error, stream, selectRun],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useRunContext(): RunContextValue {
  const value = useContext(Context);
  if (!value) throw new Error("useRunContext must be used inside RunProvider");
  return value;
}
