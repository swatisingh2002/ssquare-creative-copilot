"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useMe } from "@/components/shell";
import { Badge, Button, Card, PageHeader } from "@/components/ui";
import { api, type Me } from "@/lib/api";

type Usage = { today: { tokens: number; cost_usd: number }; limits: Record<string, number>; model: Record<string, string>; adapter: { name: string; is_mock: boolean; catalogue_version: string }; total_llm_calls: number };
type Token = { id: string; name: string; token_prefix: string; scopes: string[]; created_at: string; expires_at: string; revoked_at: string | null };
const SCOPES = ["templates:read", "projects:read", "media:read", "drafts:write"];

export default function Settings() {
  const { me, refresh } = useMe();
  const router = useRouter();
  const [usage, setUsage] = useState<Usage | null>(null);
  const [tokens, setTokens] = useState<Token[]>([]);
  const [newToken, setNewToken] = useState<string | null>(null);
  const [scopes, setScopes] = useState<string[]>(["templates:read", "projects:read"]);
  const [name, setName] = useState(me.display_name);
  const [retention, setRetention] = useState(me.memory_retention_days);
  const loadTokens = () => void api<Token[]>("/tokens").then(setTokens);
  useEffect(() => { void api<Usage>("/me/usage").then(setUsage); loadTokens(); }, []);
  async function saveProfile() { await api<Me>("/me", { method: "PATCH", json: { display_name: name, memory_retention_days: retention } }); refresh(); }
  async function create() {
    const r = await api<{ token: string }>("/tokens", { method: "POST", json: { name: "MCP client", scopes } });
    setNewToken(r.token); loadTokens();
  }
  async function revoke(id: string) { await api(`/tokens/${id}`, { method: "DELETE" }); loadTokens(); }
  async function logout() { await api("/auth/logout", { method: "POST" }); router.replace("/login"); }
  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader eyebrow="Settings" title="Account" />
      <Card className="space-y-3 p-5">
        <div className="eyebrow">Profile</div>
        <div className="text-sm">{me.email} {me.is_demo && <Badge tone="warning">Demo account</Badge>}</div>
        <label className="block text-sm">Display name<input value={name} onChange={(e) => setName(e.target.value)} className="mt-1 w-full rounded-lg border border-line-strong p-2" /></label>
        <label className="block text-sm">Memory retention (days)<input type="number" min={7} max={365} value={retention} onChange={(e) => setRetention(Number(e.target.value))} className="mt-1 w-32 rounded-lg border border-line-strong p-2" /></label>
        <Button variant="primary" size="sm" onClick={saveProfile}>Save</Button>
      </Card>
      {usage && <Card className="p-5 text-sm"><div className="eyebrow mb-2">Usage and limits</div>
        <div>Today: {usage.today.tokens.toLocaleString()} tokens · ${usage.today.cost_usd.toFixed(4)} estimated</div>
        <ul className="mt-2 grid grid-cols-2 gap-1 text-[13px] text-muted">{Object.entries(usage.limits).map(([k, v]) => <li key={k}>{k.replace(/_/g, " ")}: {v}</li>)}</ul>
        <div className="mt-3 text-[13px]">Model {usage.model.provider} · {usage.model.model} · embeddings {usage.model.embedding_model}</div>
        <div className="text-[13px]">Studio adapter: {usage.adapter.name} {usage.adapter.is_mock && <Badge tone="warning">mock</Badge>} · catalogue {usage.adapter.catalogue_version}</div>
      </Card>}
      <Card className="p-5 text-sm">
        <div className="eyebrow mb-2">MCP access tokens</div>
        <p className="mb-3 text-[13px] text-muted">For connecting an MCP client (see docs/mcp-integration.md). Tokens are scoped; writes still need an approval from you in the Approval centre.</p>
        <div className="mb-3 flex flex-wrap gap-3">{SCOPES.map((s) => (
          <label key={s} className="flex items-center gap-1 text-[13px]"><input type="checkbox" checked={scopes.includes(s)} onChange={(e) => setScopes(e.target.checked ? [...scopes, s] : scopes.filter((x) => x !== s))} />{s}</label>
        ))}</div>
        <Button size="sm" onClick={create} disabled={!scopes.length}>Create token</Button>
        {newToken && <div className="mt-3 rounded-lg bg-warning-soft p-3 text-[12px]">Copy now, it is shown once: <code className="break-all">{newToken}</code></div>}
        <ul className="mt-3 space-y-1">{tokens.map((t) => (
          <li key={t.id} className="flex items-center justify-between text-[13px]"><span><code>{t.token_prefix}…</code> {t.scopes.join(", ")} {t.revoked_at && <Badge tone="danger">revoked</Badge>}</span>
            {!t.revoked_at && <Button size="sm" variant="ghost" onClick={() => revoke(t.id)}>Revoke</Button>}</li>
        ))}</ul>
      </Card>
      <Button variant="danger" onClick={logout}>Sign out</Button>
    </div>
  );
}
