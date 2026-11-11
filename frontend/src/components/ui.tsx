import { useState, type ReactNode } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import { ApiError } from "../services/api";
import { humanize } from "../services/format";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

// ------------------------------------------------------------------ status

type Tone = "neutral" | "accent" | "ok" | "warn" | "bad" | "violet";

const TONE: Record<Tone, string> = {
  neutral: "border-ink-600 text-fg-muted bg-ink-800",
  accent: "border-accent/40 text-accent-strong bg-accent/10",
  ok: "border-ok/40 text-ok bg-ok/10",
  warn: "border-warn/40 text-warn bg-warn/10",
  bad: "border-bad/40 text-bad bg-bad/10",
  violet: "border-violet/40 text-violet bg-violet/10",
};

const STATUS_TONE: Record<string, Tone> = {
  succeeded: "ok", supported: "ok", accept: "ok", approved: "ok", active: "ok", idle: "neutral",
  running: "accent", busy: "accent",
  paused: "warn", blocked: "warn", retrying: "warn", revise: "warn", inconclusive: "warn", pending: "neutral", timeout: "warn",
  failed: "bad", refuted: "bad", reject: "bad", denied: "bad",
  queued: "neutral", cancelled: "neutral", retired: "neutral", archived: "neutral", proposed: "neutral",
  info: "neutral", minor: "neutral", major: "warn", critical: "bad",
};

/** Hex colours matching the status tones, for graph nodes and charts. */
export const STATUS_HEX: Record<string, string> = {
  succeeded: "#4cb782", running: "#5b9cf5", queued: "#6b7584", pending: "#6b7584", blocked: "#d9a441",
  retrying: "#d9a441", paused: "#d9a441", failed: "#e0635d", cancelled: "#4a5361",
};

export function toneOf(status: string | null | undefined): Tone {
  return STATUS_TONE[status ?? ""] ?? "neutral";
}

export function Badge({ tone = "neutral", children, title, className }: { tone?: Tone; children: ReactNode; title?: string; className?: string }) {
  return (
    <span title={title} className={cx("inline-flex items-center gap-1 rounded border px-1.5 py-px text-2xs font-medium whitespace-nowrap", TONE[tone], className)}>
      {children}
    </span>
  );
}

export function StatusBadge({ status, pulse }: { status: string | null | undefined; pulse?: boolean }) {
  const tone = toneOf(status);
  const live = pulse ?? (status === "running" || status === "busy" || status === "retrying");
  return (
    <Badge tone={tone}>
      <span className={cx("h-1.5 w-1.5 rounded-full bg-current", live && "animate-pulse")} />
      {humanize(status)}
    </Badge>
  );
}

/** Provenance labels: anything that is not a real measurement is marked. */
export function SimulatedBadge({ label = "Simulated", title }: { label?: string; title?: string }) {
  return (
    <Badge tone="warn" title={title ?? "This value did not come from real execution"} className="uppercase tracking-wide">
      {label}
    </Badge>
  );
}

export function ProvenanceBadges({ provider, executor, demo, synthetic }: { provider?: string | null; executor?: string | null; demo?: boolean; synthetic?: boolean }) {
  return (
    <>
      {provider === "mock" && <SimulatedBadge label="Mock LLM" title="Mock provider: reasoning is rule-based and token counts are estimates" />}
      {executor === "mock" && <SimulatedBadge label="Simulated runs" title="Mock executor: experiment metrics are simulated, no code was executed" />}
      {synthetic && <SimulatedBadge label="Synthetic data" title="The dataset is generated, not collected" />}
      {demo && <SimulatedBadge label="Demo" title="Demo project" />}
    </>
  );
}

// ------------------------------------------------------------------ layout pieces

export function Card({ title, actions, children, className, bodyClass }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClass?: string }) {
  return (
    <section className={cx("card flex flex-col min-w-0", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 px-4 py-2.5 border-b border-ink-700 min-h-[42px]">
          <h2 className="text-xs font-semibold tracking-wide text-fg uppercase">{title}</h2>
          {actions && <div className="flex items-center gap-2 flex-wrap justify-end">{actions}</div>}
        </header>
      )}
      <div className={cx("min-w-0 flex-1", bodyClass ?? "p-4")}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 mb-5">
      <div className="min-w-0">
        <h1 className="text-lg font-semibold text-fg">{title}</h1>
        {subtitle && <p className="text-fg-muted text-xs mt-1 max-w-3xl">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Stat({ label, value, hint, tone, badge }: { label: string; value: ReactNode; hint?: ReactNode; tone?: Tone; badge?: ReactNode }) {
  const colour = tone === "ok" ? "text-ok" : tone === "bad" ? "text-bad" : tone === "warn" ? "text-warn" : tone === "accent" ? "text-accent-strong" : "text-fg";
  return (
    <div className="card px-4 py-3 min-w-0">
      <div className="flex items-center justify-between gap-2">
        <span className="label truncate">{label}</span>
        {badge}
      </div>
      <div className={cx("mt-1.5 text-2xl font-semibold num leading-tight", colour)}>{value}</div>
      {hint && <div className="mt-1 text-xs text-fg-muted">{hint}</div>}
    </div>
  );
}

export function KeyValue({ items, columns = 1 }: { items: [ReactNode, ReactNode][]; columns?: 1 | 2 }) {
  return (
    <dl className={cx("grid gap-x-6 gap-y-1.5 text-xs", columns === 2 ? "sm:grid-cols-2" : "")}>
      {items.map(([key, value], index) => (
        <div key={index} className="flex justify-between gap-4 min-w-0 border-b border-ink-800 pb-1.5">
          <dt className="text-fg-muted shrink-0">{key}</dt>
          <dd className="text-fg text-right min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Mono({ children, title, className }: { children: ReactNode; title?: string; className?: string }) {
  return <span title={title} className={cx("font-mono text-xs", className)}>{children}</span>;
}

/** Truncated hash with the full value on hover and click-to-copy. */
export function Hash({ value, length = 12 }: { value: string | null | undefined; length?: number }) {
  const [copied, setCopied] = useState(false);
  if (!value) return <span className="text-fg-faint">—</span>;
  return (
    <button
      type="button"
      title={`${value} (click to copy)`}
      className="font-mono text-xs text-fg-muted hover:text-fg"
      onClick={() => {
        void navigator.clipboard?.writeText(value).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1200);
        });
      }}
    >
      {copied ? "copied" : `${value.slice(0, length)}…`}
    </button>
  );
}

export function ProgressBar({ fraction, tone = "accent", active }: { fraction: number | null; tone?: "accent" | "ok" | "bad" | "warn"; active?: boolean }) {
  const colour = tone === "ok" ? "bg-ok" : tone === "bad" ? "bg-bad" : tone === "warn" ? "bg-warn" : "bg-accent";
  return (
    <div className="h-1.5 w-full rounded-full bg-ink-700 overflow-hidden" role="progressbar" aria-valuenow={fraction === null ? undefined : Math.round(fraction * 100)} aria-valuemin={0} aria-valuemax={100}>
      <div className={cx("h-full rounded-full transition-all duration-500", colour, active && "animate-pulse")} style={{ width: `${Math.round((fraction ?? 0) * 100)}%` }} />
    </div>
  );
}

export function Tabs<K extends string>({ tabs, value, onChange }: { tabs: { key: K; label: ReactNode; count?: number }[]; value: K; onChange: (key: K) => void }) {
  return (
    <div className="flex gap-1 border-b border-ink-700 overflow-x-auto overflow-y-hidden" role="tablist">
      {tabs.map((tab) => (
        <button
          key={tab.key}
          role="tab"
          aria-selected={tab.key === value}
          onClick={() => onChange(tab.key)}
          className={cx(
            "px-3 py-2 text-xs font-medium whitespace-nowrap border-b-2 -mb-px transition-colors",
            tab.key === value ? "border-accent text-fg" : "border-transparent text-fg-muted hover:text-fg",
          )}
        >
          {tab.label}
          {tab.count !== undefined && <span className="ml-1.5 text-fg-faint num">{tab.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Toggle({ checked, onChange, label, hint, disabled }: { checked: boolean; onChange: (value: boolean) => void; label: string; hint?: string; disabled?: boolean }) {
  return (
    <label className={cx("flex items-start gap-2.5 cursor-pointer select-none", disabled && "opacity-50 cursor-not-allowed")}>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cx("mt-0.5 relative h-4 w-7 shrink-0 rounded-full border transition-colors", checked ? "bg-accent border-accent" : "bg-ink-700 border-ink-600")}
      >
        <span className={cx("absolute top-px h-3 w-3 rounded-full bg-ink-950 transition-all", checked ? "left-3.5" : "left-px bg-fg-muted")} />
      </button>
      <span className="min-w-0">
        <span className="block text-xs text-fg">{label}</span>
        {hint && <span className="block text-2xs text-fg-faint">{hint}</span>}
      </span>
    </label>
  );
}

// ------------------------------------------------------------------ states

export function Spinner({ className }: { className?: string }) {
  return <span className={cx("inline-block h-3.5 w-3.5 rounded-full border-2 border-ink-600 border-t-accent animate-spin", className)} aria-hidden />;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2.5 py-10 text-fg-muted text-xs" role="status">
      <Spinner /> {label}…
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-10 px-6">
      <div className="h-8 w-8 rounded border border-dashed border-ink-600 mb-3" aria-hidden />
      <p className="text-sm text-fg font-medium">{title}</p>
      {children && <p className="text-xs text-fg-muted mt-1.5 max-w-md">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "Unexpected error";
  const status = error instanceof ApiError && error.status ? `HTTP ${error.status}` : null;
  return (
    <div className="flex flex-col items-center justify-center text-center py-10 px-6" role="alert">
      <p className="text-sm text-bad font-medium">Could not load data {status && <span className="text-fg-faint font-normal">({status})</span>}</p>
      <p className="text-xs text-fg-muted mt-1.5 max-w-md break-words">{message}</p>
      {onRetry && (
        <button className="btn mt-4" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function InlineError({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p className="text-xs text-bad mt-2 break-words" role="alert">
      {error instanceof Error ? error.message : String(error)}
    </p>
  );
}

/** Renders loading / error / data for a query; `children` receives defined data. */
export function Query<D>({ query, children, loadingLabel }: { query: UseQueryResult<D>; children: (data: D) => ReactNode; loadingLabel?: string }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  return <Loading label={loadingLabel} />;
}

export function Notice({ tone = "neutral", title, children }: { tone?: "neutral" | "warn" | "bad" | "accent"; title?: string; children: ReactNode }) {
  const style = tone === "warn" ? "border-warn/40 bg-warn/5" : tone === "bad" ? "border-bad/40 bg-bad/5" : tone === "accent" ? "border-accent/40 bg-accent/5" : "border-ink-600 bg-ink-850";
  const head = tone === "warn" ? "text-warn" : tone === "bad" ? "text-bad" : tone === "accent" ? "text-accent-strong" : "text-fg";
  return (
    <div className={cx("rounded border px-3.5 py-2.5 text-xs text-fg-muted", style)}>
      {title && <div className={cx("font-semibold mb-1", head)}>{title}</div>}
      {children}
    </div>
  );
}

export function LiveDot({ state }: { state: "live" | "connecting" | "ended" | "idle" }) {
  const label = state === "live" ? "Live" : state === "connecting" ? "Connecting" : state === "ended" ? "Stream ended" : "Not connected";
  return (
    <span className="inline-flex items-center gap-1.5 text-2xs text-fg-muted" title="Server-sent event stream">
      <span className={cx("h-1.5 w-1.5 rounded-full", state === "live" ? "bg-ok animate-pulse" : state === "connecting" ? "bg-warn animate-pulse" : "bg-ink-600")} />
      {label}
    </span>
  );
}
