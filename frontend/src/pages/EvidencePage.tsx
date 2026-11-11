import { useMemo, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { JsonView } from "../components/JsonView";
import { RunBar } from "../components/RunScope";
import { Badge, Card, Empty, Notice, PageHeader, Query, StatusBadge, Tabs, Toggle, cx } from "../components/ui";
import { useRunContext } from "../features/RunContext";
import { useEvidence } from "../hooks/queries";
import { api } from "../services/api";
import { fmtDateTime, fmtMetric, fmtPercent, humanize, shortId } from "../services/format";
import type { EvidenceClaim, EvidenceOut, EvidenceSource, Hypothesis, MemoryItem } from "../types/api";

type Tab = "sources" | "claims" | "hypotheses" | "memory";

function Meter({ value, label }: { value: number; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-2xs text-fg-muted" title={`${label} ${value.toFixed(2)}`}>
      {label}
      <span className="h-1 w-12 rounded-full bg-ink-700 overflow-hidden"><span className="block h-full bg-accent" style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} /></span>
      <span className="num text-fg">{value.toFixed(2)}</span>
    </span>
  );
}

function Sources({ sources }: { sources: EvidenceSource[] }) {
  if (!sources.length) return <Empty title="No sources collected">The research analyst stores retrieved sources here once the research task completes.</Empty>;
  const paraphrased = sources.some((s) => s.meta?.paraphrased_summary);
  return (
    <div>
      {paraphrased && (
        <div className="p-4 pb-0">
          <Notice tone="warn" title="Summaries are paraphrased">Snippets are paraphrased summaries from the research provider, not quotations from the cited works. Check the original publication before relying on a statement.</Notice>
        </div>
      )}
      <ul className="divide-y divide-ink-800">
        {sources.map((s) => (
          <li key={s.id} className="px-4 py-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-accent-strong">{s.ref}</span>
              <span className="text-fg font-medium">{s.title}</span>
              <Badge title="Research provider">{s.provider}</Badge>
              {s.meta?.paraphrased_summary && <Badge tone="warn">paraphrased summary</Badge>}
              {(s.meta?.flagged_patterns?.length ?? 0) > 0 && <Badge tone="bad" title={s.meta.flagged_patterns!.join(", ")}>flagged content</Badge>}
            </div>
            <p className="text-fg-muted mt-1">{s.citation}{s.url && <> · <a className="text-accent underline" href={s.url} target="_blank" rel="noreferrer">link</a></>}</p>
            <p className="text-fg mt-1.5 leading-relaxed">{s.snippet}</p>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-2">
              <Meter label="relevance" value={s.relevance} />
              <Meter label="quality" value={s.quality} />
              {(s.meta?.techniques ?? []).map((t) => <Badge key={t}>{t}</Badge>)}
              <span className="text-2xs text-fg-faint num ml-auto">retrieved {fmtDateTime(s.retrieved_at)}</span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

const CLAIM_KINDS: { key: EvidenceClaim["kind"]; label: string; tone: "ok" | "accent" | "warn"; note: string }[] = [
  { key: "retrieved_fact", label: "Retrieved facts", tone: "ok", note: "Stated by a stored source." },
  { key: "interpretation", label: "Interpretations", tone: "accent", note: "The analyst's reading of the sources." },
  { key: "unverified", label: "Unverified", tone: "warn", note: "Plausible, but not backed by a retrieved source." },
];

function Claims({ claims }: { claims: EvidenceClaim[] }) {
  if (!claims.length) return <Empty title="No claims recorded">Claims are extracted by the research task and labelled by how well they are grounded.</Empty>;
  return (
    <div className="grid lg:grid-cols-3 gap-4 p-4">
      {CLAIM_KINDS.map((kind) => {
        const items = claims.filter((c) => c.kind === kind.key);
        return (
          <div key={kind.key} className="min-w-0">
            <div className="flex items-center gap-2 mb-1"><Badge tone={kind.tone}>{kind.label}</Badge><span className="num text-xs text-fg-muted">{items.length}</span></div>
            <p className="text-2xs text-fg-faint mb-2.5">{kind.note}</p>
            {items.length === 0 ? <p className="text-xs text-fg-faint">None.</p> : (
              <ul className="space-y-2">
                {items.map((c, i) => (
                  <li key={i} className="rounded border border-ink-700 bg-ink-850 px-3 py-2 text-xs">
                    <p className="text-fg leading-relaxed">{c.claim}</p>
                    <p className="text-2xs text-fg-muted mt-1.5">{c.source_ref ? <><span className="font-mono text-accent-strong">{c.source_ref}</span> · {c.citation}</> : "No source"}</p>
                    <div className="flex flex-wrap gap-x-3 gap-y-1 mt-1.5 items-center">
                      <Meter label="rel." value={c.relevance} />
                      <Meter label="qual." value={c.quality} />
                      {c.techniques.map((t) => <Badge key={t}>{t}</Badge>)}
                    </div>
                    {c.cautions.length > 0 && <ul className="mt-1.5 text-2xs text-warn list-disc pl-4">{c.cautions.map((x) => <li key={x}>{x}</li>)}</ul>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}

function HypothesisCard({ h, runId }: { h: Hypothesis; runId: string }) {
  const supporting = h.evidence.filter((e) => e.stance === "supports");
  const cautionary = h.evidence.filter((e) => e.stance !== "supports");
  return (
    <li className="px-4 py-3.5 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-fg font-semibold">{h.key}</span>
        <StatusBadge status={h.status} pulse={false} />
        {h.verdict?.technique && <Badge>{h.verdict.technique}</Badge>}
      </div>
      <p className="text-fg mt-1.5 leading-relaxed">{h.statement}</p>
      {h.verdict?.rationale && <p className={cx("mt-2 rounded border px-2.5 py-1.5", h.status === "supported" ? "border-ok/30 bg-ok/5" : h.status === "refuted" ? "border-bad/30 bg-bad/5" : "border-ink-700 bg-ink-850")}><span className="text-fg-muted">Outcome: </span>{h.verdict.rationale}</p>}
      <div className="grid md:grid-cols-2 gap-x-6 gap-y-1 mt-2.5 text-fg-muted">
        <p><span className="text-fg-faint">Independent variable: </span>{h.independent_variable}</p>
        <p><span className="text-fg-faint">Dependent variable: </span>{h.dependent_variable}</p>
        <p><span className="text-fg-faint">Comparison: </span>{h.comparison}</p>
        <p><span className="text-fg-faint">Expected outcome: </span>{h.expected_outcome}</p>
        <p className="md:col-span-2"><span className="text-fg-faint">Validation: </span>{h.validation_strategy}</p>
        <p className="md:col-span-2"><span className="text-fg-faint">Confounders: </span>{h.confounders.join("; ")}</p>
      </div>
      <div className="grid md:grid-cols-3 gap-4 mt-3">
        <div>
          <div className="label mb-1">Supporting sources ({supporting.length})</div>
          {supporting.length ? <ul className="space-y-0.5">{supporting.map((e) => <li key={e.ref}><span className="font-mono text-ok">{e.ref}</span> <span className="text-fg-muted">{e.title}</span></li>)}</ul> : <p className="text-fg-faint">None.</p>}
        </div>
        <div>
          <div className="label mb-1">Cautionary sources ({cautionary.length})</div>
          {cautionary.length ? <ul className="space-y-0.5">{cautionary.map((e) => <li key={e.ref}><span className="font-mono text-warn">{e.ref}</span> <span className="text-fg-muted">{e.title}</span> <span className="text-fg-faint">({e.stance})</span></li>)}</ul> : <p className="text-fg-faint">None.</p>}
        </div>
        <div>
          <div className="label mb-1">Linked experiments ({h.experiments.length})</div>
          {h.experiments.length ? <ul className="space-y-0.5">{h.experiments.map((key) => <li key={key}><Link className="font-mono text-accent hover:underline" to={`/experiments?run=${runId}`}>{key}</Link></li>)}</ul> : <p className="text-fg-faint">Not tested yet.</p>}
        </div>
      </div>
    </li>
  );
}

// ------------------------------------------------------------------ memory

const MEMORY_KINDS = ["episodic", "semantic", "procedural", "performance"];

function MemoryRow({ item, search }: { item: MemoryItem; search: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <li className={cx("px-4 py-3 text-xs", item.status === "archived" && "opacity-60")}>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="accent">{item.kind}</Badge>
        <button className="text-fg font-medium text-left hover:text-accent-strong" onClick={() => setOpen((v) => !v)}>{item.title}</button>
        <Badge title={item.supersedes_id ? `Supersedes ${item.supersedes_id}` : undefined}>v{item.version}{item.supersedes_id ? " · supersedes earlier" : ""}</Badge>
        {item.status === "archived" && <Badge tone="warn">archived</Badge>}
        {search && item.score !== null && (
          <span className="ml-auto text-2xs text-fg-muted num">score <span className="text-fg">{fmtMetric(item.score, 3)}</span> · similarity <span className="text-fg">{fmtMetric(item.similarity, 3)}</span></span>
        )}
      </div>
      <p className={cx("text-fg-muted mt-1.5 leading-relaxed whitespace-pre-wrap", !open && "line-clamp-2")}>{item.content}</p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1.5 text-2xs text-fg-faint">
        {item.tags.map((t) => <Badge key={t}>{t}</Badge>)}
        <span>quality <span className="num text-fg-muted">{item.source_quality === null ? "—" : item.source_quality.toFixed(2)}</span></span>
        <span>accessed <span className="num text-fg-muted">{item.access_count}×</span></span>
        <span>embedder {item.embedder ?? "—"}</span>
        {item.workflow_id && <Link className="text-accent hover:underline" to={`/workflow?run=${item.workflow_id}`}>run {shortId(item.workflow_id)}</Link>}
        <span className="num">{fmtDateTime(item.created_at)}</span>
        {item.expires_at && <span className="num">expires {fmtDateTime(item.expires_at)}</span>}
        <button className="text-accent hover:underline" onClick={() => setOpen((v) => !v)}>{open ? "Less" : "More"}</button>
      </div>
      {open && <div className="mt-2"><JsonView value={item.meta} maxHeight={160} /></div>}
    </li>
  );
}

function MemoryBrowser() {
  const [kind, setKind] = useState("");
  const [archived, setArchived] = useState(false);
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const memory = useQuery({
    queryKey: ["memory", kind, archived, query],
    queryFn: () => api.memory({ kind: kind || undefined, include_archived: archived || undefined, query: query || undefined, limit: 100 }),
    placeholderData: (prev) => prev,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setQuery(draft.trim());
  };
  const counts = memory.data?.counts ?? {};
  return (
    <div>
      <div className="p-4 border-b border-ink-800 space-y-3">
        <form onSubmit={submit} className="flex flex-wrap gap-2">
          <input className="input flex-1 min-w-[220px]" placeholder="Similarity search, e.g. leakage in imbalanced data" value={draft} maxLength={500} onChange={(e) => setDraft(e.target.value)} />
          <button className="btn btn-primary" type="submit">Search</button>
          {query && <button className="btn" type="button" onClick={() => { setDraft(""); setQuery(""); }}>Clear</button>}
        </form>
        <div className="flex flex-wrap items-center gap-1.5">
          <button className={cx("btn", kind === "" && "!border-accent !text-fg")} onClick={() => setKind("")}>All kinds</button>
          {MEMORY_KINDS.map((k) => (
            <button key={k} className={cx("btn", kind === k && "!border-accent !text-fg")} onClick={() => setKind(k)}>{humanize(k)} <span className="num text-fg-faint">{counts[k] ?? 0}</span></button>
          ))}
          <span className="ml-auto"><Toggle label="Include archived versions" checked={archived} onChange={setArchived} disabled={!!query} hint={query ? "Search covers active items only" : undefined} /></span>
        </div>
        {memory.data?.mode === "search" && memory.data.weights && (
          <p className="text-2xs text-fg-muted">
            Ranked by score = {Object.entries(memory.data.weights).map(([k, w]) => `${w} × ${k.replace(/_/g, " ")}`).join(" + ")}. Similarity uses the configured embedder; with the hashing embedder it reflects token overlap, not semantics.
          </p>
        )}
      </div>
      <Query query={memory} loadingLabel="Loading memory">
        {(data) =>
          data.items.length === 0 ? (
            <Empty title={query ? "No matching memory items" : "Organisational memory is empty"}>{query ? "Try different terms or remove the kind filter." : "The memory curator stores lessons, procedures and outcomes when a run finishes."}</Empty>
          ) : (
            <>
              <p className="px-4 py-2 text-2xs text-fg-faint border-b border-ink-800">{data.mode === "search" ? `${data.items.length} results for “${query}”` : `Showing ${data.items.length} of ${data.total} items, newest first`}</p>
              <ul className="divide-y divide-ink-800">{data.items.map((item) => <MemoryRow key={item.id} item={item} search={data.mode === "search"} />)}</ul>
            </>
          )
        }
      </Query>
    </div>
  );
}

// ------------------------------------------------------------------ page

function RunEvidence({ runId, tab }: { runId: string; tab: Exclude<Tab, "memory"> }) {
  const { live } = useRunContext();
  const evidence = useEvidence(runId, live);
  return (
    <Query query={evidence} loadingLabel="Loading evidence">
      {(data: EvidenceOut) => (
        <>
          {tab === "sources" && <Sources sources={data.sources} />}
          {tab === "claims" && <Claims claims={data.claims} />}
          {tab === "hypotheses" && (data.hypotheses.length ? <ul className="divide-y divide-ink-800">{data.hypotheses.map((h) => <HypothesisCard key={h.id} h={h} runId={runId} />)}</ul> : <Empty title="No hypotheses yet">Hypotheses are generated from the collected evidence, then tested by experiments.</Empty>)}
          {tab !== "hypotheses" && data.limitations.length > 0 && (
            <div className="p-4 border-t border-ink-800">
              <div className="label mb-1.5">Limitations of this evidence</div>
              <ul className="list-disc pl-4 text-xs text-fg-muted space-y-1">{data.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
            </div>
          )}
        </>
      )}
    </Query>
  );
}

export default function EvidencePage() {
  const { runId, live } = useRunContext();
  const [tab, setTab] = useState<Tab>("sources");
  const evidence = useEvidence(runId, live);
  const counts = useMemo(() => ({ sources: evidence.data?.sources.length, claims: evidence.data?.claims.length, hypotheses: evidence.data?.hypotheses.length }), [evidence.data]);
  const supported = evidence.data?.hypotheses.filter((h) => h.status === "supported").length;
  return (
    <>
      <PageHeader title="Evidence & memory" subtitle="Sources, claims and hypotheses of the selected run, and the organisational memory shared across runs." />
      <RunBar />
      <Card bodyClass="p-0" title="Explorer" actions={evidence.data && evidence.data.hypotheses.length > 0 ? <span className="text-2xs text-fg-muted">{supported} of {evidence.data.hypotheses.length} hypotheses supported · mean source quality {fmtPercent(evidence.data.sources.reduce((a, s) => a + s.quality, 0) / Math.max(1, evidence.data.sources.length))}</span> : undefined}>
        <div className="px-2">
          <Tabs<Tab> value={tab} onChange={setTab} tabs={[
            { key: "sources", label: "Sources", count: counts.sources },
            { key: "claims", label: "Claims", count: counts.claims },
            { key: "hypotheses", label: "Hypotheses", count: counts.hypotheses },
            { key: "memory", label: "Organisational memory" },
          ]} />
        </div>
        {tab === "memory" ? <MemoryBrowser /> : runId ? <RunEvidence runId={runId} tab={tab} /> : <Empty title="No run selected" action={<Link className="btn btn-primary" to="/workspace">Open research workspace</Link>}>Run evidence appears once a research run exists. Organisational memory is available in its own tab.</Empty>}
      </Card>
    </>
  );
}
