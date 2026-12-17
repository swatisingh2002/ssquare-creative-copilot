"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Card, ErrorNote, PageHeader } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

type Detail = { id: string; name: string; project_type: string; page_count: number; revision: number; status: string; created_from_template_id: string; is_mock: boolean; pages: { page_id: string; text: string[] }[] };

export default function ProjectDetail() {
  const { id } = useParams<{ id: string }>();
  const [p, setP] = useState<Detail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api<Detail>(`/projects/${id}`).then(setP).catch((e) => setErr(e instanceof ApiError ? e.message : "Not found."));
  }, [id]);
  if (err) return <ErrorNote>{err}</ErrorNote>;
  if (!p) return <div className="text-sm text-muted">Loading…</div>;
  return (
    <div>
      <PageHeader eyebrow="Draft" title={p.name} description={`${p.page_count} pages from ${p.created_from_template_id} · revision ${p.revision}`}
        actions={p.is_mock ? <Badge tone="warning">Mock ssquare studio</Badge> : <Badge tone="success">ssquare studio</Badge>} />
      <div className="mb-4 text-sm">Project reference: <code data-testid="project-detail-ref">{p.id}</code></div>
      <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{p.pages.map((pg, i) => (
        <li key={pg.page_id}><Card className="aspect-[4/5] p-4"><div className="eyebrow">Page {i + 1}</div>
          {pg.text.map((t, n) => <p key={n} className={n === 0 ? "mt-2 text-[12px]" : "mt-1 text-[13px]"}>{t}</p>)}</Card></li>
      ))}</ol>
    </div>
  );
}
