import { describe, expect, it } from "vitest";
import { fmtDuration, fmtSigned, humanize, meanCiText, parseSeeds, taskProgress } from "./format";

describe("format helpers", () => {
  it("formats durations across units", () => {
    expect(fmtDuration(0.25)).toBe("250 ms");
    expect(fmtDuration(12.34)).toBe("12.3 s");
    expect(fmtDuration(125)).toBe("2m 05s");
    expect(fmtDuration(3725)).toBe("1h 02m");
    expect(fmtDuration(null)).toBe("—");
  });

  it("never invents a value for missing input", () => {
    expect(fmtSigned(undefined)).toBe("—");
    expect(fmtSigned(0.0123)).toBe("+0.0123");
    expect(fmtSigned(-0.5, 2)).toBe("−0.50");
    expect(humanize(null)).toBe("—");
    expect(humanize("adversarial_review")).toBe("Adversarial review");
  });

  it("computes task progress from status counts", () => {
    expect(taskProgress({ queued: 4, running: 1, succeeded: 17 })).toEqual({ done: 17, total: 22, fraction: 17 / 22 });
    expect(taskProgress({}).fraction).toBeNull();
    expect(taskProgress({ failed: 1, cancelled: 1, succeeded: 2 }).done).toBe(4);
  });

  it("renders mean with interval only when the interval exists", () => {
    expect(meanCiText({ mean: 0.5, low: 0.4, high: 0.6 })).toBe("0.500 [0.400, 0.600]");
    expect(meanCiText({ mean: 0.5, low: null, high: null })).toBe("0.500");
    expect(meanCiText({ mean: null, low: null, high: null })).toBe("n/a");
  });

  it("parses benchmark seeds strictly", () => {
    expect(parseSeeds("0, 1,2")).toEqual([0, 1, 2]);
    expect(parseSeeds("3 3 4")).toEqual([3, 4]);
    expect(parseSeeds("")).toBeNull();
    expect(parseSeeds("1, x")).toBeNull();
    expect(parseSeeds("-1")).toBeNull();
    expect(parseSeeds("0 1 2 3 4 5 6 7 8 9 10")).toBeNull();
  });
});
