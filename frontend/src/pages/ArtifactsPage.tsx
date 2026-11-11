import { useMemo, useState } from "react";
import { ArtifactContent, DownloadLink } from "../components/ArtifactContent";
import { RunScope } from "../components/RunScope";
import { Badge, Card, Empty, Hash, Notice, PageHeader, Query, SimulatedBadge, cx } from "../components/ui";
import { useRunContext } from "../features/RunContext";
import { useArtifacts } from "../hooks/queries";
import { fmtBytes, fmtDateTime, humanize } from "../services/format";
import type { Artifact, Run } from "../types/api";

const KIND_LABEL: Record<string, string> = { report: "Research report", chart: "Chart", evaluation: "Evaluation summary", package: "Reproducibility package", code: "Generated code", log: "Log", metrics: "Metrics", config: "Configuration", environment: "Environment", predictions: "Predictions" };
const KIND_ORDER = ["report", "chart", "evaluation", "package"];

function ExperimentFiles({ runId, live }: { runId: string; live: boolean }) {
  const all = useArtifacts(runId, live, true);
  const [kind, setKind] = useState("code");
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <Query query={all} loadingLabel="Loading experiment files">
      {(rows) => {
        const files = rows.filter((a) => a.source === "experiment");
        if (!files.length) return <Empty title="No experiment files">Generated code, logs and metrics of each sandbox run are listed here once experiments execute.</Empty>;
        const kinds = Array.from(new Set(files.map((a) => a.kind)));
        const active = kinds.includes(kind) ? kind : kinds[0];
        const shown = files.filter((a) => a.kind === active);
        const artifact = shown.find((a) => a.id === selected) ?? shown[0];
        return (
          <div>
            <div className="flex flex-wrap gap-1.5 px-4 py-2.5 border-b border-ink-800">
              {kinds.map((k) => (
                <button key={k} className={cx("btn", k === active && "!border-accent !text-fg")} onClick={() => { setKind(k); setSelected(null); }}>
                  {KIND_LABEL[k] ?? humanize(k)} <span className="num text-fg-faint">{files.filter((a) => a.kind === k).length}</span>
                </button>
              ))}
            </div>
            <div className="grid lg:grid-cols-[300px_minmax(0,1fr)]">
              <ul className="max-h-[560px] overflow-y-auto border-b lg:border-b-0 lg:border-r border-ink-800">
                {shown.map((a) => (
                  <li key={a.id}>
                    <button onClick={() => setSelected(a.id)} className={cx("w-full text-left px-4 py-2 border-b border-ink-800 border-l-2 text-xs hover:bg-ink-850", a.id === artifact?.id ? "border-l-accent bg-ink-850" : "border-l-transparent")}>
                      <span className="font-mono text-fg block truncate">{a.experiment_key}</span>
                      <span className="text-2xs text-fg-faint">{a.name} · {fmtBytes(a.size_bytes)} · {fmtDateTime(a.created_at)}</span>
                    </button>
                  </li>
                ))}
              </ul>
              <div className="p-4 min-w-0">
                {artifact && (
                  <>
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
                      <span className="text-xs"><span className="font-mono text-fg">{artifact.experiment_key}/{artifact.name}</span> <span className="text-fg-faint">sha256</span> <Hash value={artifact.sha256} /></span>
                      <DownloadLink artifact={artifact} />
                    </div>
                    <ArtifactContent key={artifact.id} artifact={artifact} maxHeight={500} />
                  </>
                )}
              </div>
            </div>
          </div>
        );
      }}
    </Query>
  );
}

function Deliverables({ artifacts, run, runId }: { artifacts: Artifact[]; run: Run | undefined; runId: string }) {
  const { live } = useRunContext();
  const ordered = useMemo(() => [...artifacts].sort((a, b) => (KIND_ORDER.indexOf(a.kind) + 1 || 99) - (KIND_ORDER.indexOf(b.kind) + 1 || 99)), [artifacts]);
  const [selected, setSelected] = useState<string | null>(null);
  const artifact = ordered.find((a) => a.id === selected) ?? ordered[0];
  const packages = ordered.filter((a) => a.kind === "package");
  const simulated = run?.config.executor === "mock";
  const mock = run?.config.provider === "mock";
  return (
    <div className="space-y-5">
      {(simulated || mock) && ordered.length > 0 && (
        <Notice tone="warn" title="Provenance of these deliverables">
          {simulated && "Experiment metrics in this run are simulated by the mock executor. "}
          {mock && "Narrative text was produced by the rule-based mock provider, not a language model. "}
          Numbers in the report are taken from stored experiment results.
        </Notice>
      )}
      <Card title="Deliverables" bodyClass="p-0" actions={packages.map((p) => <DownloadLink key={p.id} artifact={p} label="Reproducibility package (.zip)" />)}>
        {ordered.length === 0 ? (
          <Empty title="No deliverables yet">{live ? "The report, charts, evaluation summary and reproducibility package are written by the final reporting task." : "This run finished without generating deliverables."}</Empty>
        ) : (
          <div className="grid lg:grid-cols-[280px_minmax(0,1fr)]">
            <ul className="border-b lg:border-b-0 lg:border-r border-ink-800">
              {ordered.map((a) => (
                <li key={a.id}>
                  <button onClick={() => setSelected(a.id)} className={cx("w-full text-left px-4 py-2.5 border-b border-ink-800 border-l-2 hover:bg-ink-850", a.id === artifact?.id ? "border-l-accent bg-ink-850" : "border-l-transparent")}>
                    <span className="label">{KIND_LABEL[a.kind] ?? humanize(a.kind)}</span>
                    <span className="block font-mono text-xs text-fg truncate mt-0.5">{a.name}</span>
                    <span className="block text-2xs text-fg-faint mt-0.5 num">{fmtBytes(a.size_bytes)} · {fmtDateTime(a.created_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="p-5 min-w-0">
              {artifact && (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-4 pb-3 border-b border-ink-800">
                    <span className="text-xs flex flex-wrap items-center gap-2">
                      <Badge tone="accent">{KIND_LABEL[artifact.kind] ?? artifact.kind}</Badge>
                      {simulated && <SimulatedBadge />}
                      <span className="text-fg-faint">{artifact.media_type} · sha256</span> <Hash value={artifact.sha256} />
                      {typeof artifact.meta.files === "number" && <span className="text-fg-muted">{artifact.meta.files} files</span>}
                    </span>
                    <DownloadLink artifact={artifact} />
                  </div>
                  <ArtifactContent key={artifact.id} artifact={artifact} maxHeight={640} />
                </>
              )}
            </div>
          </div>
        )}
      </Card>
      <Card title="Experiment files: generated code, logs, metrics" bodyClass="p-0">
        <ExperimentFiles runId={runId} live={live} />
      </Card>
    </div>
  );
}

function ArtifactsBody({ runId, run }: { runId: string; run: Run | undefined }) {
  const { live } = useRunContext();
  const artifacts = useArtifacts(runId, live);
  return <Query query={artifacts} loadingLabel="Loading artifacts">{(rows) => <Deliverables key={runId} artifacts={rows} run={run} runId={runId} />}</Query>;
}

export default function ArtifactsPage() {
  return (
    <>
      <PageHeader title="Artifact centre" subtitle="The technical report, charts, evaluation summary and reproducibility package of the selected run, plus every file produced by its sandbox executions." />
      <RunScope>{(runId, run) => <ArtifactsBody runId={runId} run={run} />}</RunScope>
    </>
  );
}
