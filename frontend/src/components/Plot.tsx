import { lazy, Suspense } from "react";
import type { Data, Layout } from "plotly.js";
import { Loading } from "./ui";

const PlotImpl = lazy(() => import("./PlotImpl"));

export interface PlotProps {
  data: Data[];
  layout?: Partial<Layout>;
  height?: number;
}

/** Plotly chart with the platform's dark theme. The library loads on first use. */
export function Plot(props: PlotProps) {
  return (
    <Suspense fallback={<div style={{ height: props.height ?? 320 }}><Loading label="Loading chart" /></div>}>
      <PlotImpl {...props} />
    </Suspense>
  );
}
