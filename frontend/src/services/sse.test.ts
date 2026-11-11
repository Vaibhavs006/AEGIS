import { describe, expect, it } from "vitest";
import { createSseParser, type SseMessage } from "./sse";

describe("createSseParser", () => {
  it("parses named events split across chunks and skips comments and retry fields", () => {
    const out: SseMessage[] = [];
    const feed = createSseParser((m) => out.push(m));
    feed("retry: 2000\n\nid: 7\nevent: task.sta");
    feed('tus\ndata: {"seq":7}\n\n: heartbeat\n\nevent: end\ndata: {"status":"succeeded"}\n\n');
    expect(out).toEqual([
      { id: "7", event: "task.status", data: '{"seq":7}' },
      { id: undefined, event: "end", data: '{"status":"succeeded"}' },
    ]);
  });

  it("joins multi-line data and handles CRLF", () => {
    const out: SseMessage[] = [];
    createSseParser((m) => out.push(m))("data: a\r\ndata: b\r\n\r\n");
    expect(out).toEqual([{ id: undefined, event: "message", data: "a\nb" }]);
  });
});
