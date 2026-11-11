import type { Data, Layout } from "plotly.js";
import { useArtifactContent } from "../hooks/queries";
import { downloadUrl } from "../services/api";
import { fmtBytes } from "../services/format";
import type { Artifact } from "../types/api";
import { CodeBlock, JsonView } from "./JsonView";
import { Markdown } from "./Markdown";
import { Plot } from "./Plot";
import { Empty, ErrorState, Loading } from "./ui";

function tryJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

export function isPlotlyFigure(value: unknown): value is { data: Data[]; layout?: Partial<Layout> } {
  return !!value && typeof value === "object" && Array.isArray((value as { data?: unknown }).data);
}

export function DownloadLink({ artifact, label }: { artifact: Artifact; label?: string }) {
  return (
    <a className="btn" href={downloadUrl(artifact.download_url)} download={artifact.name}>
      {label ?? "Download"} <span className="text-fg-faint num">{fmtBytes(artifact.size_bytes)}</span>
    </a>
  );
}

/** Fetches an artifact's text and renders it by type: Markdown, Plotly figure, JSON, code or log. */
export function ArtifactContent({ artifact, maxHeight = 520 }: { artifact: Artifact; maxHeight?: number }) {
  const previewable = artifact.media_type !== "application/zip" && artifact.kind !== "predictions" && artifact.kind !== "package";
  const content = useArtifactContent(artifact.source, previewable ? artifact.id : null);
  if (!previewable) {
    return (
      <Empty title="No inline preview" action={<DownloadLink artifact={artifact} />}>
        {artifact.kind === "predictions" ? "Stored predictions are available as a CSV download." : "This artifact is a binary package. Download it to inspect the contents."}
      </Empty>
    );
  }
  if (content.isLoading) return <Loading label={`Loading ${artifact.name}`} />;
  if (content.isError) return <ErrorState error={content.error} onRetry={() => void content.refetch()} />;
  const text = content.data?.text;
  if (text === null || text === undefined) {
    return <Empty title="Too large to preview" action={<DownloadLink artifact={artifact} />}>The file exceeds the preview limit.</Empty>;
  }
  if (text.trim() === "") return <p className="text-xs text-fg-faint py-3">The file is empty.</p>;
  const name = artifact.name.toLowerCase();
  if (artifact.media_type === "text/markdown" || name.endsWith(".md")) return <Markdown text={text} />;
  if (name.endsWith(".json") || artifact.media_type.includes("json")) {
    const parsed = tryJson(text);
    if (artifact.kind === "chart" && isPlotlyFigure(parsed)) return <Plot data={parsed.data} layout={parsed.layout} height={380} />;
    if (parsed !== undefined) return <JsonView value={parsed} maxHeight={maxHeight} collapsedChars={20000} />;
  }
  if (artifact.kind === "code" || name.endsWith(".py")) return <CodeBlock text={text} maxHeight={maxHeight} />;
  return (
    <pre className="font-mono text-2xs leading-relaxed bg-ink-850 border border-ink-700 rounded p-3 overflow-auto text-fg-muted whitespace-pre-wrap break-words" style={{ maxHeight }}>
      {text}
    </pre>
  );
}
