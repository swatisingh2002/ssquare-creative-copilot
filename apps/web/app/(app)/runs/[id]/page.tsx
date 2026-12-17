"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Card, ErrorNote, PageHeader, statusTone } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

type Trace = {
  run: { id: string; status: string; model: string | null; prompt_versions: Record<string, string>; input_tokens: number; output_tokens: number; cost_usd: number; retry_count: number; first_event_ms: number | null; created_at: string; completed_at: string | null };
  llm_calls: { node: string; task: string; model: string; prompt_version: string; input_tokens: number; output_tokens: number; latency_ms: number; attempts: number; status: string; at: string }[];
  tool_executions: { id: string; tool: string; caller: string; status: string; attempts: number; latency_ms: number | null; error: string | null; at: string }[];
  events: { seq: number; type: string; ts: string; data: Record<string, unknown> }[];
};

export default function TraceView() {
  const { id } = useParams<{ id: string }>();
  const [t, setT] = useState<Trace | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<Trace>(`/runs/${id}/trace`).then(setT).catch((e) => setErr(e instanceof ApiError ? e.message : "Not found")); }, [id]);
  if (err) return <ErrorNote>{err}</ErrorNote>;
  if (!t) return <div className="text-sm text-muted">Loading…</div>;
  const start = new Date(t.events[0]?.ts ?? t.run.created_at).getTime();
  const total = t.run.completed_at ? new Date(t.run.completed_at).getTime() - new Date(t.run.created_at).getTime() : null;
  return (
    <div>
      <PageHeader eyebrow="Observability" title="Workflow trace" description={`Run ${t.run.id}`} actions={<Badge tone={statusTone(t.run.status)}>{t.run.status}</Badge>} />
      <div className="mb-6 grid gap-3 sm:grid-cols-4">
        {[["Model", t.run.model ?? "—"], ["Tokens", `${t.run.input_tokens} in / ${t.run.output_tokens} out`], ["Est. cost", `$${t.run.cost_usd.toFixed(5)}`],
          ["Time to first agent event", t.run.first_event_ms !== null ? `${t.run.first_event_ms} ms` : "—"], ["End-to-end", total !== null ? `${(total / 1000).toFixed(2)} s` : "—"], ["Retries", String(t.run.retry_count)],
          ["LLM calls", String(t.llm_calls.length)], ["Tool calls", String(t.tool_executions.length)]].map(([k, v]) => (
          <Card key={k} className="p-3"><div className="eyebrow">{k}</div><div className="mt-1 text-sm font-medium">{v}</div></Card>
        ))}
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="p-4"><div className="eyebrow mb-2">LLM calls (prompt versions)</div>
          <table className="w-full text-[12px]"><thead className="text-left text-muted"><tr><th>Node</th><th>Prompt</th><th>Tokens</th><th>ms</th><th>Tries</th></tr></thead>
            <tbody>{t.llm_calls.map((c, i) => <tr key={i} className="border-t border-line"><td className="py-1">{c.node}</td><td>{c.prompt_version}</td><td>{c.input_tokens}/{c.output_tokens}</td><td>{c.latency_ms}</td><td>{c.attempts}{c.status !== "succeeded" && " ✕"}</td></tr>)}</tbody></table>
        </Card>
        <Card className="p-4"><div className="eyebrow mb-2">Tool executions</div>
          <table className="w-full text-[12px]"><thead className="text-left text-muted"><tr><th>Tool</th><th>Caller</th><th>Status</th><th>ms</th><th>Tries</th></tr></thead>
            <tbody>{t.tool_executions.map((x) => <tr key={x.id} className="border-t border-line"><td className="py-1">{x.tool}</td><td>{x.caller}</td><td>{x.status}</td><td>{x.latency_ms ?? "—"}</td><td>{x.attempts}</td></tr>)}</tbody></table>
        </Card>
      </div>
      <Card className="mt-6 p-4"><div className="eyebrow mb-2">Events</div>
        <ol className="space-y-1 text-[12px]">{t.events.map((e) => (
          <li key={e.seq} className="grid grid-cols-[50px_70px_160px_1fr] gap-2"><span className="text-muted">#{e.seq}</span><span className="text-muted">+{new Date(e.ts).getTime() - start} ms</span><span className="font-medium">{e.type}</span>
            <span className="truncate text-ink-2">{String(e.data.agent ?? e.data.tool ?? "")} {String(e.data.message ?? e.data.summary ?? e.data.error ?? "")}</span></li>
        ))}</ol>
      </Card>
    </div>
  );
}
