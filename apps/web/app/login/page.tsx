"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Wordmark } from "@/components/shell";
import { Button, ErrorNote } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const next = params.get("next");
  const safeNext = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      if (mode === "login") await api("/auth/login", { method: "POST", json: { email, password } });
      else await api("/auth/register", { method: "POST", json: { email, password, display_name: name } });
      router.replace(safeNext);
    } catch (e2) {
      setErr(e2 instanceof ApiError ? e2.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  }
  async function guest() {
    setBusy(true);
    setErr(null);
    try {
      await api("/auth/guest", { method: "POST" });
      router.replace("/copilot");
    } catch (e2) {
      setErr(e2 instanceof ApiError ? e2.message : "Could not start a guest session.");
      setBusy(false);
    }
  }
  return (
    <div className="grid min-h-screen place-items-center px-4">
      <div className="w-full max-w-md">
        <div className="mb-8"><Wordmark /></div>
        <h1 className="font-display text-display-lg">{mode === "login" ? "Welcome back" : "Create an account"}</h1>
        <p className="mt-2 text-sm text-muted">Plan Instagram content with ssquare templates. Nothing is created without your approval.</p>
        <form onSubmit={submit} className="mt-6 space-y-3">
          {mode === "register" && (
            <label className="block text-sm">Name<input required value={name} onChange={(e) => setName(e.target.value)} className="mt-1 w-full rounded-xl border border-line-strong bg-surface p-2.5" /></label>
          )}
          <label className="block text-sm">Email<input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="mt-1 w-full rounded-xl border border-line-strong bg-surface p-2.5" autoComplete="email" /></label>
          <label className="block text-sm">Password<input type="password" required minLength={mode === "register" ? 10 : 1} value={password} onChange={(e) => setPassword(e.target.value)} className="mt-1 w-full rounded-xl border border-line-strong bg-surface p-2.5" autoComplete={mode === "login" ? "current-password" : "new-password"} /></label>
          {err && <ErrorNote>{err}</ErrorNote>}
          <Button type="submit" variant="primary" className="w-full" disabled={busy}>{mode === "login" ? "Sign in" : "Create account"}</Button>
        </form>
        <div className="mt-4 rounded-xl border border-line bg-surface p-4 text-sm">
          <div className="font-medium">Just looking?</div>
          <div className="text-muted">Start a private guest session. Your conversations and drafts are yours alone and are deleted after 24 hours.</div>
          <Button size="sm" variant="primary" className="mt-2" disabled={busy} onClick={guest}>Try it as a guest</Button>
          <div className="mt-3 border-t border-line pt-3 text-muted">Shared demo account: demo@ssquare.studio · copilot-demo-2026</div>
          <Button size="sm" className="mt-2" onClick={() => { setMode("login"); setEmail("demo@ssquare.studio"); setPassword("copilot-demo-2026"); }}>Fill in demo account</Button>
        </div>
        <button className="mt-4 text-sm text-accent" onClick={() => setMode(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "New here? Create an account" : "Have an account? Sign in"}
        </button>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return <Suspense><LoginForm /></Suspense>;
}
