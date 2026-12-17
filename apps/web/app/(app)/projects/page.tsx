"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Card, Empty, ErrorNote, PageHeader } from "@/components/ui";
import { api, ApiError, timeAgo, type ProjectSummary } from "@/lib/api";

export default function Projects() {
  const [items, setItems] = useState<ProjectSummary[] | null>(null);
  const [mock, setMock] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api<{ projects: ProjectSummary[]; is_mock: boolean }>("/projects")
      .then((r) => { setItems(r.projects); setMock(r.is_mock); })
      .catch((e) => setErr(e instanceof ApiError ? e.message : "Could not reach ssquare studio."));
  }, []);
  return (
    <div>
      <PageHeader eyebrow="Project handoff" title="Drafts" description="Drafts the Copilot created after your approval." />
      {mock && <div className="mb-4 rounded-xl bg-warning-soft px-4 py-3 text-sm text-warning">These drafts live in the mock ssquare adapter (demo), not in a real ssquare studio account.</div>}
      {err && <ErrorNote>{err}</ErrorNote>}
      {items && items.length === 0 && <Empty title="No drafts yet">Approve a proposal to create one.</Empty>}
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{items?.map((p) => (
        <li key={p.id}><Link href={`/projects/${p.id}`}><Card className="p-4 hover:shadow-soft">
          <div className="flex items-center gap-2"><Badge tone="plum">{p.project_type}</Badge><Badge>{p.status}</Badge></div>
          <div className="mt-2 font-display text-lg">{p.name}</div>
          <div className="text-[12px] text-muted">{p.page_count} pages · rev {p.revision} · {timeAgo(p.updated_at)}</div>
          <code className="mt-2 block text-[11px] text-subtle">{p.id}</code>
        </Card></Link></li>
      ))}</ul>
    </div>
  );
}
