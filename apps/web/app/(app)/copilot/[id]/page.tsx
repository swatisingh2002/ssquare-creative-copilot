"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ApprovalCard, HandoffCard } from "@/components/workspace/approval";
import { Composer } from "@/components/workspace/composer";
import { BriefPanel, ContentPanel, DesignPanel, QualityPanel, TemplatesPanel } from "@/components/workspace/panels";
import { Timeline } from "@/components/workspace/timeline";
import { Badge, Button, Card, ErrorNote, cx, statusLabel, statusTone } from "@/components/ui";
import { api, ApiError, type Conversation, type Message, type Run } from "@/lib/api";
import { useRun } from "@/lib/use-run";

const TABS = ["Brief", "Templates", "Design", "Content", "Quality"] as const;
type Tab = (typeof TABS)[number];

export default function Workspace() {
  const { id } = useParams<{ id: string }>();
  const [conv, setConv] = useState<Conversation | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("Brief");
  const [answers, setAnswers] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      const [c, m, r] = await Promise.all([
        api<Conversation>(`/conversations/${id}`), api<Message[]>(`/conversations/${id}/messages`), api<Run[]>(`/conversations/${id}/runs`),
      ]);
      setConv(c); setMessages(m); setRuns(r);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Could not load this conversation.");
    }
  }, [id]);
  useEffect(() => { void load(); }, [load]);

  const activeRun = runs.at(-1) ?? null;
  const { view, connection, reconnect } = useRun(activeRun?.id ?? null);

  // Refresh messages whenever the run reaches a resting state.
  useEffect(() => {
    if (["awaiting_approval", "awaiting_input", "completed", "failed", "rejected"].includes(view.status)) void load();
  }, [view.status, view.lastSeq, load]);

  // Show the slides once when a proposal is ready; after that the user's tab choice wins.
  const [autoOpened, setAutoOpened] = useState(false);
  useEffect(() => {
    if (!autoOpened && view.content && view.status === "awaiting_approval") {
      setAutoOpened(true);
      setTab("Content");
    }
  }, [view.content, view.status, autoOpened]);

  async function send(text: string) {
    setErr(null);
    try {
      const r = await api<{ run: Run }>(`/conversations/${id}/messages`, { method: "POST", json: { content: text } });
      await load();
      if (r.run.id === activeRun?.id) reconnect();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Message failed.");
    }
  }
  async function retry() {
    if (!activeRun) return;
    try { await api(`/runs/${activeRun.id}/retry`, { method: "POST" }); reconnect(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Retry failed."); }
  }
  async function answer() {
    if (!activeRun) return;
    try { await api(`/runs/${activeRun.id}/input`, { method: "POST", json: { answers } }); setAnswers({}); reconnect(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Could not send your answer."); }
  }

  const available = useMemo(() => ({
    Brief: !!view.brief, Templates: !!view.recommendations, Design: !!view.design, Content: !!view.content, Quality: !!view.quality,
  }), [view]);

  const status = view.status === "idle" ? activeRun?.status ?? "idle" : view.status;

  return (
    <div className="grid gap-6 lg:grid-cols-[300px_minmax(0,1fr)] 2xl:grid-cols-[340px_minmax(0,1fr)_300px]">
      <section aria-label="Conversation" className="flex min-h-[60vh] flex-col">
        <div className="mb-3 flex items-center justify-between gap-2">
          <h1 className="truncate font-display text-xl" title={conv?.title}>{conv?.title ?? "…"}</h1>
          <Badge tone={statusTone(status)}>{statusLabel(status)}</Badge>
        </div>
        <ol className="mb-4 flex-1 space-y-3 overflow-y-auto" data-testid="messages">
          {messages.map((m) => (
            <li key={m.id} className={cx("max-w-[92%] rounded-2xl px-4 py-3 text-[14px] leading-relaxed",
              m.role === "user" ? "ml-auto bg-ink text-white" : "border border-line bg-surface")}>
              <div className="whitespace-pre-wrap [overflow-wrap:anywhere]">{m.content}</div>
            </li>
          ))}
        </ol>
        {err && <div className="mb-3"><ErrorNote>{err}</ErrorNote></div>}
        <Composer onSend={send} disabled={view.status === "running"}
          placeholder={status === "awaiting_approval" ? "Ask for changes (approval needs the button)…" : status === "awaiting_input" ? "Answer the question…" : undefined} />
      </section>

      <section aria-label="Plan" className="min-w-0 space-y-4">
        {view.status === "awaiting_input" && view.questions && (
          <Card className="border-warning/30 p-5">
            <div className="eyebrow mb-2">A detail is missing</div>
            {view.questions.map((q) => (
              <label key={q.field} className="mb-3 block text-sm">{q.question}
                <input className="mt-1 w-full rounded-xl border border-line-strong p-2" value={answers[q.field] ?? ""}
                  onChange={(e) => setAnswers((a) => ({ ...a, [q.field]: e.target.value }))} data-testid={`answer-${q.field}`} />
              </label>
            ))}
            <Button variant="primary" onClick={answer} disabled={!Object.values(answers).some(Boolean)}>Continue</Button>
          </Card>
        )}
        {view.status === "awaiting_approval" && view.approval && (
          <ApprovalCard approval={view.approval} recs={view.recommendations} qualityPassed={view.quality?.passed} onDecided={() => { void load(); reconnect(); }} />
        )}
        {view.status === "completed" && view.result && "project_id" in view.result && <HandoffCard result={view.result} />}
        {view.status === "failed" && view.error && (
          <Card className="border-danger/30 p-5">
            <div className="eyebrow mb-1 text-danger">Workflow failed</div>
            <p className="text-sm">{view.error.message}</p>
            {view.error.retryable && <Button className="mt-3" variant="primary" onClick={retry}>Retry from last step</Button>}
          </Card>
        )}
        {view.status === "rejected" && <Card className="p-5 text-sm">Proposal rejected. Nothing was created. Send a new message to start again.</Card>}

        <Card className="p-5">
          <div role="tablist" aria-label="Plan sections" className="mb-4 flex flex-wrap gap-1">
            {TABS.map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} disabled={!available[t]} onClick={() => setTab(t)}
                className={cx("rounded-full px-3 py-1.5 text-[13px] disabled:opacity-40", tab === t ? "bg-ink text-white" : "hover:bg-chrome")}>{t}</button>
            ))}
          </div>
          <div role="tabpanel">
            {tab === "Brief" && (view.brief ? <BriefPanel brief={view.brief} /> : <p className="text-sm text-muted">The Brief Agent's output appears here.</p>)}
            {tab === "Templates" && view.recommendations && <TemplatesPanel recs={view.recommendations} />}
            {tab === "Design" && view.design && <DesignPanel design={view.design} />}
            {tab === "Content" && view.content && <ContentPanel content={view.content} />}
            {tab === "Quality" && view.quality && <QualityPanel q={view.quality} />}
          </div>
        </Card>
        {activeRun && <div className="text-[12px] text-muted">Run {activeRun.id.slice(0, 8)} · <Link className="underline" href={`/runs/${activeRun.id}`}>trace</Link></div>}
      </section>

      <aside className="lg:col-span-2 2xl:col-span-1 2xl:sticky 2xl:top-8 2xl:h-[calc(100vh-4rem)]">
        <Card className="h-full p-4"><Timeline items={view.timeline} active={view.activeAgent} connection={connection} /></Card>
      </aside>
    </div>
  );
}
