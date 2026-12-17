"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useMe } from "@/components/shell";
import { Composer } from "@/components/workspace/composer";
import { Badge, Card, Empty, PageHeader, statusLabel, statusTone } from "@/components/ui";
import { api, timeAgo, type Conversation, type ProjectSummary, type Run } from "@/lib/api";

type Usage = { today: { tokens: number; cost_usd: number }; limits: { daily_tokens: number }; model: { provider: string; model: string; embedding_model: string }; adapter: { name: string; is_mock: boolean } };

export default function Dashboard() {
  const { me } = useMe();
  const router = useRouter();
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [usage, setUsage] = useState<Usage | null>(null);
  useEffect(() => {
    void api<Conversation[]>("/conversations").then(setConvs);
    void api<Run[]>("/runs").then(setRuns);
    void api<{ projects: ProjectSummary[] }>("/projects").then((r) => setProjects(r.projects)).catch(() => setProjects([]));
    void api<Usage>("/me/usage").then(setUsage);
  }, []);
  const pending = runs.filter((r) => r.status === "awaiting_approval").length;
  async function start(text: string) {
    const c = await api<Conversation>("/conversations", { method: "POST", json: {} });
    await api(`/conversations/${c.id}/messages`, { method: "POST", json: { content: text } });
    router.push(`/copilot/${c.id}`);
  }
  return (
    <div>
      <PageHeader eyebrow="Dashboard" title={`Hello, ${me.display_name.split(" ")[0]}`} description="Describe an idea and the Copilot plans it with ssquare templates." />
      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="space-y-6">
          <Composer onSend={start} />
          <section>
            <div className="mb-3 flex items-center justify-between"><h2 className="font-display text-display-md">Recent conversations</h2><Link href="/history" className="text-sm text-accent">All history</Link></div>
            {convs.length === 0 ? <Empty title="No conversations yet">Start with a request above.</Empty> : (
              <ul className="grid gap-3 sm:grid-cols-2">
                {convs.slice(0, 6).map((c) => {
                  const r = runs.find((x) => x.conversation_id === c.id);
                  return (
                    <li key={c.id}><Link href={`/copilot/${c.id}`}><Card className="p-4 transition hover:shadow-soft">
                      <div className="line-clamp-2 text-sm font-medium">{c.title}</div>
                      <div className="mt-2 flex items-center gap-2 text-[12px] text-muted">{r && <Badge tone={statusTone(r.status)}>{statusLabel(r.status)}</Badge>}{timeAgo(c.updated_at)}</div>
                    </Card></Link></li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>
        <div className="space-y-4">
          <Card className="p-5"><div className="eyebrow">Waiting for you</div>
            <div className="mt-2 font-display text-3xl">{pending}</div><div className="text-sm text-muted">proposal{pending === 1 ? "" : "s"} to review</div>
            <Link href="/approvals" className="mt-3 inline-block text-sm text-accent">Open approval centre</Link></Card>
          <Card className="p-5"><div className="eyebrow">Drafts</div>
            <div className="mt-2 font-display text-3xl">{projects.length}</div><div className="text-sm text-muted">created by the Copilot</div>
            <Link href="/projects" className="mt-3 inline-block text-sm text-accent">View drafts</Link></Card>
          {usage && <Card className="p-5 text-[13px]"><div className="eyebrow mb-2">System</div>
            <div>Model: {usage.model.provider} · {usage.model.model}</div>
            <div>Embeddings: {usage.model.embedding_model}</div>
            <div>Studio: {usage.adapter.name}{usage.adapter.is_mock ? " (demo)" : ""}</div>
            <div className="mt-2 text-muted">Today: {usage.today.tokens.toLocaleString()} / {usage.limits.daily_tokens.toLocaleString()} tokens</div></Card>}
        </div>
      </div>
    </div>
  );
}
