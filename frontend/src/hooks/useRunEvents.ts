import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, api, eventsUrl } from "../services/api";
import { createSseParser } from "../services/sse";
import type { RunEvent } from "../types/api";

export type StreamState = "idle" | "connecting" | "live" | "ended";

export interface RunEventStream {
  events: RunEvent[];
  state: StreamState;
}

const MAX_EVENTS = 5000;
const RECONNECT_MS = 2000;
const INVALIDATE_MS = 350;

/**
 * Event history plus the live SSE stream of one run. Every live event invalidates the
 * run's queries (throttled), so graph, agent and experiment views refetch as work happens.
 */
export function useRunEventStream(runId: string | null): RunEventStream {
  const queryClient = useQueryClient();
  const [stream, setStream] = useState<RunEventStream & { runId: string | null }>({ runId, events: [], state: "idle" });

  useEffect(() => {
    if (!runId) return;
    const controller = new AbortController();
    const seen = new Set<string>();
    let cursor = 0;
    let finished = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const update = (patch: (prev: RunEventStream) => RunEventStream) =>
      setStream((prev) => ({ runId, ...patch(prev.runId === runId ? prev : { events: [], state: "connecting" }) }));

    const push = (incoming: RunEvent[]) => {
      const fresh = incoming.filter((e) => !seen.has(e.id));
      if (!fresh.length) return;
      for (const event of fresh) {
        seen.add(event.id);
        cursor = Math.max(cursor, event.seq);
      }
      update((prev) => {
        const merged = [...prev.events, ...fresh].sort((a, b) => a.seq - b.seq);
        return { ...prev, events: merged.length > MAX_EVENTS ? merged.slice(-MAX_EVENTS) : merged };
      });
    };

    const invalidate = () => {
      if (timer) return;
      timer = setTimeout(() => {
        timer = undefined;
        void queryClient.invalidateQueries({ queryKey: ["run", runId] });
        void queryClient.invalidateQueries({ queryKey: ["runs"] });
        void queryClient.invalidateQueries({ queryKey: ["projects"] });
        void queryClient.invalidateQueries({ queryKey: ["overview"] });
      }, INVALIDATE_MS);
    };

    const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

    async function loadHistory() {
      for (;;) {
        const { events } = await api.eventHistory(runId!, cursor);
        if (controller.signal.aborted) return;
        push(events);
        if (events.length < 2000) return;
      }
    }

    async function listen() {
      const response = await fetch(eventsUrl(runId!, cursor), { signal: controller.signal, headers: { Accept: "text/event-stream" } });
      if (!response.ok || !response.body) throw new Error(`event stream failed (HTTP ${response.status})`);
      update((prev) => ({ ...prev, state: "live" }));
      const parse = createSseParser((message) => {
        if (message.event === "end") {
          finished = true;
          invalidate();
          return;
        }
        try {
          push([JSON.parse(message.data) as RunEvent]);
          invalidate();
        } catch {
          // A malformed frame is skipped; the next refetch still shows current state.
        }
      });
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        parse(decoder.decode(value, { stream: true }));
        if (finished) {
          void reader.cancel();
          break;
        }
      }
    }

    async function run() {
      update(() => ({ events: [], state: "connecting" }));
      while (!controller.signal.aborted && !finished) {
        try {
          await loadHistory();
          if (controller.signal.aborted) return;
          await listen();
        } catch (error) {
          if (controller.signal.aborted) return;
          // A run that does not exist will never stream; do not keep retrying.
          if (error instanceof ApiError && error.status === 404) finished = true;
        }
        if (finished || controller.signal.aborted) break;
        update((prev) => ({ ...prev, state: "connecting" }));
        await sleep(RECONNECT_MS);
      }
      if (!controller.signal.aborted) update((prev) => ({ ...prev, state: "ended" }));
    }

    void run();
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [runId, queryClient]);

  if (stream.runId !== runId) return { events: [], state: runId ? "connecting" : "idle" };
  return { events: stream.events, state: stream.state };
}
