"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ApprovalView } from "@ssquare/contracts";
import { Badge, Button, Card, Empty, ErrorNote, PageHeader, statusLabel, statusTone } from "@/components/ui";
import { api, ApiError, timeAgo } from "@/lib/api";

const FILTERS = ["pending", "all", "executed", "rejected", "expired", "superseded"] as const;

export default function Approvals() {
  const [items, setItems] = useState<ApprovalView[]>([]);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("pending");
  const [open, setOpen] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    void api<unknown[]>(`/approvals${filter === "all" ? "" : `?status=${filter}`}`).then((r) => setItems(r.map((x) => ApprovalView.parse(x))));
  }, [filter]);
  useEffect(load, [load]);
  async function act(a: ApprovalView, decision: string) {
    setErr(null);
    try {
      if (decision === "reissue") await api(`/approvals/${a.approval_id}/reissue`, { method: "POST" });
      else await api(`/approvals/${a.approval_id}/decision`, { method: "POST", json: { decision, proposal_version: a.proposal_version } });
      load();
    } catch (e) { setErr(e instanceof ApiError ? e.message : "Failed."); }
  }
  return (
    <div>
      <PageHeader eyebrow="Human in the loop" title="Approval centre" description="Every change to ssquare studio waits here for you. Approval is bound to your account, the exact action and the proposal version." />
      <div className="mb-4 flex flex-wrap gap-2">{FILTERS.map((f) => (
        <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)} className={`rounded-full border px-3 py-1 text-[13px] ${filter === f ? "border-ink bg-ink text-white" : "border-line bg-surface"}`}>{f}</button>
      ))}</div>
      {err && <div className="mb-4"><ErrorNote>{err}</ErrorNote></div>}
      {items.length === 0 ? <Empty title="Nothing here">No {filter === "all" ? "" : filter} approvals.</Empty> : (
        <ul className="space-y-3" data-testid="approval-list">{items.map((a) => {
          const params = a.action_params as { name?: string; template_id?: string; slide_count?: number; slides?: { index: number; title: string; body?: string | null }[] };
          const action = (a.proposal as { action?: { summary?: string } }).action;
          return (
            <li key={a.approval_id}><Card className="p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2"><Badge tone={statusTone(a.status)}>{statusLabel(a.status)}</Badge><Badge tone="plum">v{a.proposal_version}</Badge><span className="text-[12px] text-muted">{timeAgo(a.created_at)}</span></div>
                  <div className="mt-1 text-sm font-medium">{action?.summary ?? `${a.action_name}: ${params.name}`}</div>
                  <div className="text-[12px] text-muted">{params.template_id} · {params.slide_count} slides · hash {a.proposal_hash.slice(0, 10)}…</div>
                </div>
                <div className="flex gap-2">
                  <Button size="sm" variant="ghost" onClick={() => setOpen(open === a.approval_id ? null : a.approval_id)}>{open === a.approval_id ? "Hide" : "Review"}</Button>
                  {a.status === "pending" && <><Button size="sm" variant="primary" onClick={() => act(a, "approve")}>Approve</Button><Button size="sm" variant="danger" onClick={() => act(a, "reject")}>Reject</Button></>}
                  {a.status === "expired" && <Button size="sm" onClick={() => act(a, "reissue")}>Re-issue</Button>}
                  <Link href={`/runs/${a.run_id}`}><Button size="sm" variant="ghost">Trace</Button></Link>
                </div>
              </div>
              {open === a.approval_id && (
                <div className="mt-4 border-t border-line pt-3 text-[13px]">
                  <div className="eyebrow mb-2">Exact action parameters</div>
                  <ol className="space-y-1">{params.slides?.map((s) => <li key={s.index}><b>{s.index}.</b> {s.title}{s.body ? ` — ${s.body}` : ""}</li>)}</ol>
                  <div className="mt-2 text-[12px] text-muted">Expires {new Date(a.expires_at).toLocaleString()}</div>
                </div>
              )}
            </Card></li>
          );
        })}</ul>
      )}
    </div>
  );
}
