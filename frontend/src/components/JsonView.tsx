import { useState } from "react";

/** Pretty-printed JSON, collapsed past a size limit so large payloads stay scannable. */
export function JsonView({ value, maxHeight = 320, collapsedChars = 4000 }: { value: unknown; maxHeight?: number; collapsedChars?: number }) {
  const [expanded, setExpanded] = useState(false);
  if (value === null || value === undefined) return <p className="text-xs text-fg-faint">None</p>;
  const text = JSON.stringify(value, null, 2);
  const long = text.length > collapsedChars;
  const shown = long && !expanded ? `${text.slice(0, collapsedChars)}\n…` : text;
  return (
    <div>
      <pre className="font-mono text-2xs leading-relaxed bg-ink-850 border border-ink-700 rounded p-3 overflow-auto text-fg-muted whitespace-pre" style={{ maxHeight: expanded ? undefined : maxHeight }}>
        {shown}
      </pre>
      {long && (
        <button className="text-2xs text-accent mt-1.5 hover:underline" onClick={() => setExpanded((v) => !v)}>
          {expanded ? "Collapse" : `Show all (${text.length.toLocaleString()} characters)`}
        </button>
      )}
    </div>
  );
}

export function CodeBlock({ text, maxHeight = 480 }: { text: string; maxHeight?: number }) {
  const lines = text.split("\n");
  return (
    <div className="bg-ink-850 border border-ink-700 rounded overflow-auto" style={{ maxHeight }}>
      <table className="font-mono text-2xs leading-relaxed w-full border-collapse">
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
              <td className="select-none text-right text-fg-faint px-2.5 align-top w-10 border-r border-ink-700 bg-ink-900 sticky left-0">{index + 1}</td>
              <td className="px-3 whitespace-pre text-fg-muted">{line || " "}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
