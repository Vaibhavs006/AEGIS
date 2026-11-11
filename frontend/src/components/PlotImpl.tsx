import Plotly from "plotly.js-dist-min";
import createPlotlyComponent from "react-plotly.js/factory";
import type { PlotProps } from "./Plot";
import { darkLayout } from "./plotTheme";

const PlotlyPlot = createPlotlyComponent(Plotly);

export default function PlotImpl({ data, layout, height = 320 }: PlotProps) {
  return (
    <PlotlyPlot
      data={data}
      layout={darkLayout(layout, height)}
      config={{ displaylogo: false, responsive: true, modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"] }}
      useResizeHandler
      style={{ width: "100%", height }}
    />
  );
}
