import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Empty } from "./components/ui";
import { RunProvider } from "./features/RunContext";
import AgentsPage from "./pages/AgentsPage";
import ArtifactsPage from "./pages/ArtifactsPage";
import BenchmarksPage from "./pages/BenchmarksPage";
import EvidencePage from "./pages/EvidencePage";
import ExperimentsPage from "./pages/ExperimentsPage";
import IntelligencePage from "./pages/IntelligencePage";
import OverviewPage from "./pages/OverviewPage";
import WorkflowPage from "./pages/WorkflowPage";
import WorkspacePage from "./pages/WorkspacePage";

export default function App() {
  return (
    <RunProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<OverviewPage />} />
          <Route path="workspace" element={<WorkspacePage />} />
          <Route path="agents" element={<AgentsPage />} />
          <Route path="workflow" element={<WorkflowPage />} />
          <Route path="experiments" element={<ExperimentsPage />} />
          <Route path="evidence" element={<EvidencePage />} />
          <Route path="artifacts" element={<ArtifactsPage />} />
          <Route path="benchmarks" element={<BenchmarksPage />} />
          <Route path="intelligence" element={<IntelligencePage />} />
          <Route path="*" element={<div className="card"><Empty title="Page not found">This address does not match any view.</Empty></div>} />
        </Route>
      </Routes>
    </RunProvider>
  );
}
