"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, PageHeader, statusLabel, statusTone } from "@/components/ui";
import { api, timeAgo, type Conversation, type Run } from "@/lib/api";

export default function History() {
  const [convs, setConvs] = useState<Conversation[] | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const load = () => {
    void api<Conversation[]>("/conversations").then(setConvs);
    void api<Run[]>("/runs").then(setRuns);
  };
  useEffect(load, []);
  async function remove(id: string) {
    if (!window.confirm("Delete this conversation and its workflow history? Drafts already created are kept.")) return;
    await api(`/conversations/${id}`, { method: "DELETE" });
    load();
  }
  return (
    <div>
      <PageHeader eyebrow="Conversation history" title="History" description="Every request, with its workflow runs. Delete a conversation to remove its messages and runs." />
      {convs?.length === 0 && <Empty title="No history yet" />}
      <ul className="space-y-2" data-testid="history-list">{convs?.map((c) => {
        const rs = runs.filter((r) => r.conversation_id === c.id);
        return (
          <li key={c.id}><Card className="flex flex-wrap items-center justify-between gap-3 p-4">
            <div className="min-w-0"><Link href={`/copilot/${c.id}`} className="font-medium hover:underline">{c.title}</Link>
              <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-muted">{timeAgo(c.updated_at)} · {rs.length} run{rs.length === 1 ? "" : "s"}
                {rs.slice(0, 3).map((r) => <Badge key={r.id} tone={statusTone(r.status)}>{statusLabel(r.status)}</Badge>)}</div>
              {c.summary && <p className="mt-2 whitespace-pre-wrap text-[12px] text-ink-2">{c.summary}</p>}
            </div>
            <Button size="sm" variant="ghost" onClick={() => remove(c.id)}>Delete</Button>
          </Card></li>
        );
      })}</ul>
    </div>
  );
}
