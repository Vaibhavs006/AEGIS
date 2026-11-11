/** Pure formatting helpers. No value is invented: missing input renders as an em dash. */

export const DASH = "—";

export function fmtNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function fmtMetric(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  return value.toFixed(digits);
}

export function fmtSigned(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(digits)}`;
}

export function fmtPercent(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  return `${(value * 100).toFixed(digits)}%`;
}

export function fmtCompact(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  if (Math.abs(value) < 10_000) return fmtNumber(value);
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value);
}

export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return DASH;
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  if (m < 60) return `${m}m ${String(s).padStart(2, "0")}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

export function fmtMs(ms: number | null | undefined): string {
  return ms === null || ms === undefined ? DASH : fmtDuration(ms / 1000);
}

export function fmtCost(usd: number | null | undefined): string {
  if (usd === null || usd === undefined || Number.isNaN(usd)) return DASH;
  return `$${usd.toFixed(usd > 0 && usd < 1 ? 4 : 2)}`;
}

export function fmtBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return DASH;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} kB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return DASH;
  return date.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return DASH;
  return date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function secondsBetween(start: string | null | undefined, end: string | null | undefined, now = Date.now()): number | null {
  if (!start) return null;
  const a = new Date(start).getTime();
  const b = end ? new Date(end).getTime() : now;
  if (Number.isNaN(a) || Number.isNaN(b)) return null;
  return Math.max(0, (b - a) / 1000);
}

export function shortId(id: string | null | undefined, length = 8): string {
  return id ? id.slice(0, length) : DASH;
}

/** "adversarial_review" -> "Adversarial review" */
export function humanize(value: string | null | undefined): string {
  if (!value) return DASH;
  const text = value.replace(/[_.]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Share of tasks in a terminal state, from a status->count map. Null when there are no tasks. */
export function taskProgress(counts: Record<string, number> | undefined): { done: number; total: number; fraction: number | null } {
  const entries = Object.entries(counts ?? {});
  const total = entries.reduce((sum, [, n]) => sum + n, 0);
  const done = entries.filter(([s]) => s === "succeeded" || s === "failed" || s === "cancelled").reduce((sum, [, n]) => sum + n, 0);
  return { done, total, fraction: total ? done / total : null };
}

export function meanCiText(stat: { mean: number | null; low: number | null; high: number | null } | undefined, digits = 3): string {
  if (!stat || stat.mean === null) return "n/a";
  if (stat.low === null || stat.high === null) return stat.mean.toFixed(digits);
  return `${stat.mean.toFixed(digits)} [${stat.low.toFixed(digits)}, ${stat.high.toFixed(digits)}]`;
}

/** "0, 1,2" -> [0, 1, 2]; null when any token is not a non-negative integer or the count is outside 1..10. */
export function parseSeeds(text: string): number[] | null {
  const tokens = text.split(/[\s,]+/).filter(Boolean);
  if (tokens.length < 1 || tokens.length > 10) return null;
  const seeds = tokens.map((t) => (/^\d+$/.test(t) ? Number(t) : NaN));
  return seeds.some(Number.isNaN) ? null : Array.from(new Set(seeds));
}
