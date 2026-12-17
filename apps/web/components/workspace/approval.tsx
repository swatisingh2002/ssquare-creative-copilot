"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { TemplateRecommendations } from "@ssquare/contracts";
import { api, ApiError } from "@/lib/api";
import type { RunView } from "@/lib/run-state";
import { Badge, Button, Card, ErrorNote } from "../ui";

function useCountdown(iso?: string) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  if (!iso) return null;
  const s = Math.floor((new Date(iso).getTime() - now) / 1000);
  return s;
}

export function ApprovalCard({ approval, recs, qualityPassed, onDecided }: {
  approval: NonNullable<RunView["approval"]>; recs?: TemplateRecommendations; qualityPassed?: boolean; onDecided: () => void;
}) {
  const [mode, setMode] = useState<"idle" | "changes">("idle");
  const [note, setNote] = useState("");
  const [template, setTemplate] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const left = useCountdown(approval.expires_at);
  const expired = left !== null && left <= 0;

  async function decide(decision: "approve" | "reject" | "request_changes") {
    setBusy(true);
    setErr(null);
    try {
      await api(`/approvals/${approval.approval_id}/decision`, {
        method: "POST",
        json: { decision, proposal_version: approval.proposal_version, note: note || null, selected_template_id: template || null },
      });
      onDecided();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Could not send your decision.");
    } finally {
      setBusy(false);
    }
  }
  async function reissue() {
    setBusy(true);
    try {
      await api(`/approvals/${approval.approval_id}/reissue`, { method: "POST" });
      onDecided();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Could not re-issue.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="border-plum/30 p-5" >
      <div data-testid="approval-card">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <span className="eyebrow">Approval required</span>
          <Badge tone="plum">Proposal v{approval.proposal_version}</Badge>
          {qualityPassed !== undefined && <Badge tone={qualityPassed ? "success" : "danger"}>{qualityPassed ? "Quality passed" : "Quality issues"}</Badge>}
          {left !== null && <span className="text-[12px] text-muted" aria-live="polite">{expired ? "Expired" : `Expires in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`}</span>}
        </div>
        <p className="font-display text-lg">{approval.summary}</p>
        <p className="mt-1 text-[13px] text-muted">
          Nothing is created until you approve. Approval applies only to this exact version; any change creates a new version.
        </p>
        {err && <div className="mt-3"><ErrorNote>{err}</ErrorNote></div>}
        {expired ? (
          <div className="mt-4"><Button variant="primary" disabled={busy} onClick={reissue}>Re-issue proposal</Button></div>
        ) : mode === "changes" ? (
          <div className="mt-4 space-y-3">
            <label className="block text-[13px]">What should change?
              <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={1000}
                className="mt-1 w-full rounded-xl border border-line-strong bg-surface p-3 text-sm" placeholder="e.g. Make it shorter and more playful" />
            </label>
            {recs && (
              <label className="block text-[13px]">Template
                <select value={template} onChange={(e) => setTemplate(e.target.value)} className="mt-1 block w-full rounded-xl border border-line-strong bg-surface p-2 text-sm">
                  <option value="">Keep the selected template</option>
                  {recs.recommendations.map((r) => <option key={r.template_id} value={r.template_id}>{r.name}</option>)}
                </select>
              </label>
            )}
            <div className="flex gap-2">
              <Button variant="primary" disabled={busy || (!note && !template)} onClick={() => decide("request_changes")}>Send changes</Button>
              <Button variant="ghost" onClick={() => setMode("idle")}>Cancel</Button>
            </div>
          </div>
        ) : (
          <div className="mt-4 flex flex-wrap gap-2">
            <Button variant="primary" disabled={busy} onClick={() => decide("approve")}>Approve and create draft</Button>
            <Button disabled={busy} onClick={() => setMode("changes")}>Request changes</Button>
            <Button variant="danger" disabled={busy} onClick={() => decide("reject")}>Reject</Button>
          </div>
        )}
      </div>
    </Card>
  );
}

export function HandoffCard({ result }: { result: Record<string, unknown> }) {
  const [saved, setSaved] = useState<string[]>([]);
  const suggestions = (result.memory_suggestions as { category: string; key: string; value: string }[] | undefined) ?? [];
  const isMock = Boolean(result.is_mock);
  async function save(s: { category: string; key: string; value: string }) {
    await api("/memories", { method: "PUT", json: s });
    setSaved((x) => [...x, s.key]);
  }
  return (
    <Card className="border-success/30 p-5">
      <div data-testid="handoff-card">
        <div className="mb-2 flex items-center gap-2"><span className="eyebrow">Draft created</span>
          {isMock ? <Badge tone="warning">Mock ssquare studio</Badge> : <Badge tone="success">ssquare studio</Badge>}</div>
        <p className="font-display text-xl">{String(result.name)}</p>
        <dl className="mt-3 grid grid-cols-[140px_1fr] gap-y-1 text-[13px]">
          <dt className="text-muted">Project reference</dt><dd><code data-testid="project-ref">{String(result.project_id)}</code></dd>
          <dt className="text-muted">Pages</dt><dd>{String(result.page_count)}</dd>
          <dt className="text-muted">Revision</dt><dd>{String(result.revision)}</dd>
          <dt className="text-muted">Studio path</dt><dd><code className="break-all">{String(result.open_url_path)}</code></dd>
        </dl>
        {isMock && (
          <p className="mt-3 text-[12px] text-muted">
            This draft lives in the Copilot&apos;s mock adapter, not in a real ssquare studio account. The studio path shows where it would open once the production API exists.
          </p>
        )}
        <div className="mt-4 flex flex-wrap gap-2">
          <Link href={`/projects/${String(result.project_id)}`}><Button variant="primary" size="sm">View draft</Button></Link>
        </div>
        {suggestions.length > 0 && (
          <div className="mt-4 rounded-xl bg-accent-tint p-3 text-[13px]">
            <div className="mb-1 font-medium">Remember this for next time?</div>
            {suggestions.map((s) => (
              <div key={s.key} className="flex items-center justify-between gap-2">
                <span>{s.category.replace("_", " ")}: {s.value}</span>
                {saved.includes(s.key) ? <span className="text-success">Saved</span>
                  : <Button size="sm" onClick={() => save(s)}>Save preference</Button>}
              </div>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}
