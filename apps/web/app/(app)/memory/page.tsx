"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/shell";
import { Badge, Button, Card, Empty, ErrorNote, PageHeader } from "@/components/ui";
import { api, ApiError, type Me, type Memory } from "@/lib/api";

const CATEGORIES = ["visual_style", "colours", "content_format", "typography", "tone", "other"];

export default function MemoryPage() {
  const { me, refresh } = useMe();
  const [items, setItems] = useState<Memory[]>([]);
  const [form, setForm] = useState({ category: "visual_style", key: "", value: "" });
  const [editing, setEditing] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => void api<Memory[]>("/memories").then(setItems), []);
  useEffect(load, [load]);
  async function save(body: { category: string; key: string; value: string }) {
    setErr(null);
    try { await api("/memories", { method: "PUT", json: body }); setForm({ category: "visual_style", key: "", value: "" }); setEditing(null); load(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Could not save."); }
  }
  async function del(id: string) { await api(`/memories/${id}`, { method: "DELETE" }); load(); }
  async function clear() { if (window.confirm("Delete all saved preferences?")) { await api("/memories", { method: "DELETE" }); load(); } }
  async function toggle() { await api<Me>("/me", { method: "PATCH", json: { personalization_enabled: !me.personalization_enabled } }); refresh(); }
  return (
    <div className="max-w-3xl">
      <PageHeader eyebrow="Memory" title="Your creative preferences" description="Only preferences you explicitly save are remembered. They are private to your account and expire after your retention period." />
      <Card className="mb-6 flex items-center justify-between p-4">
        <div><div className="text-sm font-medium">Personalisation</div><div className="text-[12px] text-muted">{me.personalization_enabled ? "Saved preferences shape new briefs." : "Saved preferences are ignored."} Retention: {me.memory_retention_days} days.</div></div>
        <Button onClick={toggle} data-testid="toggle-personalisation" aria-pressed={me.personalization_enabled}>{me.personalization_enabled ? "Turn off" : "Turn on"}</Button>
      </Card>
      {err && <div className="mb-4"><ErrorNote>{err}</ErrorNote></div>}
      {items.length === 0 ? <Empty title="No saved preferences">Say “remember that I prefer minimal designs” in the Copilot, or add one below.</Empty> : (
        <ul className="mb-6 space-y-2" data-testid="memory-list">{items.map((m) => (
          <li key={m.id}><Card className="flex items-center justify-between gap-3 p-3">
            {editing === m.id ? (
              <form className="flex flex-1 gap-2" onSubmit={(e) => { e.preventDefault(); const v = new FormData(e.currentTarget).get("v"); void save({ category: m.category, key: m.key, value: String(v) }); }}>
                <input name="v" defaultValue={m.value} className="flex-1 rounded-lg border border-line-strong p-1.5 text-sm" aria-label="Value" />
                <Button size="sm" variant="primary" type="submit">Save</Button>
              </form>
            ) : (
              <div className="min-w-0 text-sm"><Badge>{m.category.replace("_", " ")}</Badge> <span className="ml-1 font-medium">{m.value}</span>
                <div className="text-[11px] text-muted">{m.key} · {m.source.replace("_", " ")}{m.expires_at ? ` · expires ${new Date(m.expires_at).toLocaleDateString()}` : ""}</div></div>
            )}
            <div className="flex gap-1">
              <Button size="sm" variant="ghost" onClick={() => setEditing(editing === m.id ? null : m.id)}>{editing === m.id ? "Cancel" : "Edit"}</Button>
              <Button size="sm" variant="ghost" onClick={() => del(m.id)} aria-label={`Delete ${m.key}`}>Delete</Button>
            </div>
          </Card></li>
        ))}</ul>
      )}
      <Card className="p-4">
        <div className="eyebrow mb-3">Add a preference</div>
        <form className="grid gap-2 sm:grid-cols-[160px_160px_1fr_auto]" onSubmit={(e) => { e.preventDefault(); void save(form); }}>
          <select aria-label="Category" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} className="rounded-lg border border-line-strong p-2 text-sm">{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
          <input aria-label="Key" required pattern="[a-z0-9_]+" placeholder="key_name" value={form.key} onChange={(e) => setForm({ ...form, key: e.target.value })} className="rounded-lg border border-line-strong p-2 text-sm" />
          <input aria-label="Value" required maxLength={300} placeholder="e.g. pastel colours" value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} className="rounded-lg border border-line-strong p-2 text-sm" />
          <Button type="submit" variant="primary">Add</Button>
        </form>
      </Card>
      {items.length > 0 && <Button className="mt-4" variant="danger" size="sm" onClick={clear}>Delete all</Button>}
    </div>
  );
}
