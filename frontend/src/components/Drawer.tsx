import { useEffect, type ReactNode } from "react";

export function Drawer({ open, title, subtitle, onClose, children, width = "max-w-2xl" }: { open: boolean; title: ReactNode; subtitle?: ReactNode; onClose: () => void; children: ReactNode; width?: string }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <aside className={`relative h-full w-full ${width} bg-ink-900 border-l border-ink-700 shadow-2xl flex flex-col`}>
        <header className="flex items-start justify-between gap-4 px-5 py-3.5 border-b border-ink-700">
          <div className="min-w-0">
            <div className="text-sm font-semibold text-fg break-words">{title}</div>
            {subtitle && <div className="text-xs text-fg-muted mt-0.5">{subtitle}</div>}
          </div>
          <button className="btn shrink-0" onClick={onClose} aria-label="Close">
            Close
          </button>
        </header>
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">{children}</div>
      </aside>
    </div>
  );
}

export function DrawerSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="label mb-2">{title}</h3>
      {children}
    </section>
  );
}
