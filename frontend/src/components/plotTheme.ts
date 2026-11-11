import type { Layout } from "plotly.js";

export const SERIES = ["#5b9cf5", "#d9a441", "#4cb782", "#a48cf0", "#e0635d", "#58c4c9", "#c98bd6", "#9aa4b2"];

const AXIS = {
  gridcolor: "#232a33",
  linecolor: "#313a46",
  zerolinecolor: "#3a4452",
  tickfont: { color: "#9aa4b2", size: 11 },
  automargin: true,
};

type AxisLike = Record<string, unknown> & { title?: unknown };

function themedAxis(axis: unknown): Record<string, unknown> {
  const given = (axis ?? {}) as AxisLike;
  const title = typeof given.title === "string" ? { text: given.title } : ((given.title ?? {}) as Record<string, unknown>);
  return { ...AXIS, ...given, gridcolor: AXIS.gridcolor, linecolor: AXIS.linecolor, zerolinecolor: AXIS.zerolinecolor, tickfont: AXIS.tickfont, title: { ...title, font: { color: "#9aa4b2", size: 11 } } };
}

/**
 * Apply the dark theme on top of any layout, including figure JSON produced by the
 * backend with Plotly's default light template. Every axis key (xaxis, yaxis2, ...) is themed.
 */
export function darkLayout(layout: Partial<Layout> | undefined, height: number): Partial<Layout> {
  const given = { ...(layout ?? {}) } as Record<string, unknown>;
  delete given.template;
  const axes: Record<string, unknown> = { xaxis: themedAxis(given.xaxis), yaxis: themedAxis(given.yaxis) };
  for (const key of Object.keys(given)) {
    if (/^[xy]axis\d*$/.test(key)) axes[key] = themedAxis(given[key]);
  }
  const title = typeof given.title === "string" ? { text: given.title } : (given.title as Record<string, unknown> | undefined);
  return {
    ...given,
    ...axes,
    title: title ? { ...title, font: { color: "#e4e8ee", size: 13 }, x: 0, xanchor: "left" } : undefined,
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { color: "#e4e8ee", family: "Inter, ui-sans-serif, system-ui, sans-serif", size: 12 },
    colorway: SERIES,
    legend: { ...((given.legend as object) ?? {}), font: { color: "#9aa4b2", size: 11 }, bgcolor: "rgba(0,0,0,0)" },
    hoverlabel: { bgcolor: "#191e25", bordercolor: "#313a46", font: { color: "#e4e8ee", size: 12 } },
    margin: { l: 48, r: 16, t: title ? 40 : 16, b: 40, ...((given.margin as object) ?? {}) },
    height,
    autosize: true,
  } as Partial<Layout>;
}
