import { NavLink, Outlet, useSearchParams } from "react-router-dom";
import { useHealth } from "../hooks/queries";
import { cx } from "./ui";

const NAV: { heading: string; items: { to: string; label: string; scoped?: boolean }[] }[] = [
  { heading: "Platform", items: [{ to: "/", label: "Overview" }, { to: "/workspace", label: "Research workspace" }] },
  {
    heading: "Run",
    items: [
      { to: "/agents", label: "Agent organization", scoped: true },
      { to: "/workflow", label: "Live workflow", scoped: true },
      { to: "/experiments", label: "Experiment laboratory", scoped: true },
      { to: "/evidence", label: "Evidence & memory", scoped: true },
      { to: "/artifacts", label: "Artifact centre", scoped: true },
    ],
  },
  { heading: "System", items: [{ to: "/benchmarks", label: "Benchmark centre" }, { to: "/intelligence", label: "Intelligence" }] },
];

function SystemStatus() {
  const health = useHealth();
  const data = health.data;
  const ok = data?.status === "ok";
  return (
    <div className="px-4 py-3 border-t border-ink-700 text-2xs text-fg-muted space-y-1">
      <div className="flex items-center gap-2">
        <span className={cx("h-1.5 w-1.5 rounded-full", health.isError ? "bg-bad" : ok ? "bg-ok" : data ? "bg-warn" : "bg-ink-600")} />
        <span className="text-fg">{health.isError ? "API unreachable" : data ? `API ${data.status}` : "Checking API"}</span>
        {data && <span className="ml-auto num text-fg-faint">v{data.version}</span>}
      </div>
      {data && (
        <>
          <div className="flex justify-between"><span>LLM provider</span><span className={data.llm_provider === "mock" ? "text-warn" : "text-fg"}>{data.llm_provider}</span></div>
          <div className="flex justify-between"><span>Executor</span><span className={data.executor === "mock" ? "text-warn" : "text-fg"}>{data.executor}</span></div>
          <div className="flex justify-between"><span>Sandbox</span><span title={data.checks.sandbox} className={data.checks.sandbox === "ok" ? "text-fg" : "text-warn"}>{data.checks.sandbox?.split(":")[0] ?? "—"}</span></div>
        </>
      )}
    </div>
  );
}

export function Layout() {
  const [params] = useSearchParams();
  const run = params.get("run");
  const suffix = run ? `?run=${run}` : "";
  return (
    <div className="min-h-screen md:flex">
      <aside className="md:w-56 md:shrink-0 md:h-screen md:sticky md:top-0 bg-ink-900 border-b md:border-b-0 md:border-r border-ink-700 flex md:flex-col">
        <div className="px-4 py-3.5 md:border-b border-ink-700 flex items-center gap-2.5 shrink-0">
          <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden>
            <path d="M10 1.5 17.5 5v5.2c0 4-3 7.2-7.5 8.3-4.5-1.1-7.5-4.3-7.5-8.3V5z" fill="none" stroke="#5b9cf5" strokeWidth="1.5" />
            <path d="M6.5 10 9 12.5 13.5 7.5" fill="none" stroke="#5b9cf5" strokeWidth="1.5" />
          </svg>
          <div className="leading-tight">
            <div className="text-sm font-semibold tracking-[0.18em] text-fg">AEGIS</div>
            <div className="text-2xs text-fg-faint hidden md:block">Autonomous ML research</div>
          </div>
        </div>
        <nav className="flex md:flex-col md:flex-1 overflow-x-auto md:overflow-y-auto md:py-3 items-center md:items-stretch gap-1 md:gap-0 px-2 md:px-0" aria-label="Primary">
          {NAV.map((group) => (
            <div key={group.heading} className="flex md:block md:mb-4 gap-1">
              <div className="label px-4 mb-1.5 hidden md:block">{group.heading}</div>
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={`${item.to}${suffix}`}
                  end={item.to === "/"}
                  className={({ isActive }) =>
                    cx(
                      "block whitespace-nowrap px-3 md:px-4 py-1.5 text-xs md:border-l-2 rounded md:rounded-none transition-colors",
                      isActive ? "md:border-accent text-fg bg-ink-800" : "md:border-transparent text-fg-muted hover:text-fg hover:bg-ink-850",
                    )
                  }
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="hidden md:block">
          <SystemStatus />
        </div>
      </aside>
      <main className="flex-1 min-w-0 px-4 sm:px-6 py-5 max-w-[1680px]">
        <Outlet />
      </main>
    </div>
  );
}
