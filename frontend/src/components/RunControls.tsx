import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../services/api";
import type { Run } from "../types/api";
import { Spinner } from "./ui";

/** Pause / resume / cancel for one run. Cancel needs a second click to confirm. */
export function RunControls({ run, compact }: { run: Run; compact?: boolean }) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const mutation = useMutation({
    mutationFn: (action: "pause" | "resume" | "cancel") => api.controlRun(run.id, action),
    onSettled: () => {
      setConfirming(false);
      void queryClient.invalidateQueries({ queryKey: ["run", run.id] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      void queryClient.invalidateQueries({ queryKey: ["overview"] });
    },
  });
  const terminal = run.status === "succeeded" || run.status === "failed" || run.status === "cancelled";
  if (terminal) return null;
  const pending = run.control !== "none";
  return (
    <div className="flex items-center gap-1.5 flex-wrap">
      {mutation.isPending && <Spinner />}
      {run.status === "running" && (
        <button className="btn" disabled={mutation.isPending || pending} onClick={() => mutation.mutate("pause")} title="Takes effect at the next checkpoint between task batches">
          {run.control === "pause" ? "Pausing…" : "Pause"}
        </button>
      )}
      {run.status === "paused" && (
        <button className="btn btn-primary" disabled={mutation.isPending} onClick={() => mutation.mutate("resume")}>
          Resume
        </button>
      )}
      {confirming ? (
        <>
          <button className="btn btn-danger" disabled={mutation.isPending} onClick={() => mutation.mutate("cancel")}>
            Confirm cancel
          </button>
          <button className="btn" onClick={() => setConfirming(false)}>
            Keep
          </button>
        </>
      ) : (
        <button className="btn btn-danger" disabled={mutation.isPending || run.control === "cancel"} onClick={() => setConfirming(true)}>
          {run.control === "cancel" ? "Cancelling…" : compact ? "Cancel" : "Cancel run"}
        </button>
      )}
      {mutation.isError && <span className="text-2xs text-bad max-w-[16rem] truncate" title={mutation.error.message}>{mutation.error.message}</span>}
    </div>
  );
}
