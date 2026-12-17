"use client";

import type { TimelineItem } from "@/lib/run-state";
import { cx } from "../ui";

const DOT: Record<TimelineItem["kind"], string> = {
  start: "bg-ink", agent: "bg-accent", progress: "bg-line-strong", tool: "bg-saffron", approval: "bg-plum",
  pause: "bg-warning", resume: "bg-accent", done: "bg-success", failed: "bg-danger",
};

export function Timeline({ items, active, connection }: { items: TimelineItem[]; active?: string; connection?: string }) {
  return (
    <section aria-label="Activity timeline" className="flex h-full flex-col">
      <div className="mb-3 flex items-center justify-between">
        <div className="eyebrow">Activity</div>
        {connection && connection !== "open" && connection !== "closed" && (
          <span className="text-[11px] text-warning" role="status">{connection === "reconnecting" ? "Reconnecting…" : "Connecting…"}</span>
        )}
      </div>
      {active && (
        <div className="mb-3 flex items-center gap-2 rounded-xl bg-accent-tint px-3 py-2 text-[13px] text-accent-strong" role="status">
          <span className="pulse-dot h-2 w-2 rounded-full bg-accent" /> {active} is working…
        </div>
      )}
      <ol className="min-h-0 flex-1 space-y-0 overflow-y-auto 2xl:max-h-none max-h-80" data-testid="timeline">
        {items.length === 0 && <li className="text-sm text-muted">Events will appear here as the agents work.</li>}
        {items.map((it) => (
          <li key={it.seq} className="relative flex gap-3 pb-3 pl-1" data-kind={it.kind}>
            <span className={cx("mt-1.5 h-2 w-2 shrink-0 rounded-full", DOT[it.kind], it.ok === false && "bg-danger")} />
            <div className="min-w-0">
              <div className={cx("text-[13px]", it.kind === "progress" ? "text-ink-2" : "font-medium")}>{it.title}</div>
              {it.detail && <div className="text-[12px] text-muted">{it.detail}</div>}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
