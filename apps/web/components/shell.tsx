"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, type Me } from "@/lib/api";
import { cx } from "./ui";

const MeCtx = createContext<{ me: Me; refresh: () => void } | null>(null);
export const useMe = () => {
  const v = useContext(MeCtx);
  if (!v) throw new Error("useMe outside AppShell");
  return v;
};

const NAV = [
  { href: "/", label: "Dashboard" },
  { href: "/copilot", label: "Copilot" },
  { href: "/approvals", label: "Approval centre" },
  { href: "/projects", label: "Drafts" },
  { href: "/history", label: "History" },
  { href: "/memory", label: "Memory" },
  { href: "/settings", label: "Settings" },
];

export function Wordmark() {
  return (
    <span className="inline-flex items-center gap-2">
      <span aria-hidden className="relative block h-5 w-5">
        <span className="absolute left-0 top-0 h-3.5 w-3.5 rounded-[3px] bg-ink" />
        <span className="absolute bottom-0 right-0 h-3.5 w-3.5 rounded-[3px] border-2 border-accent bg-bg" />
      </span>
      <span className="text-[15px] font-semibold tracking-tight">ssquare</span>
      <span className="font-display text-[15px] italic text-ink-2">copilot</span>
    </span>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [tick, setTick] = useState(0);
  const router = useRouter();
  const path = usePathname();
  useEffect(() => {
    api<Me>("/me")
      .then(setMe)
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) router.replace(`/login?next=${encodeURIComponent(path)}`);
      });
  }, [tick, router, path]);
  if (!me) return <div className="grid min-h-screen place-items-center text-sm text-muted">Loading…</div>;
  return (
    <MeCtx.Provider value={{ me, refresh: () => setTick((t) => t + 1) }}>
      <div className="flex min-h-screen">
        <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-line bg-chrome px-4 py-5 md:flex">
          <Link href="/" className="mb-8 px-2"><Wordmark /></Link>
          <nav className="flex flex-col gap-1" aria-label="Main">
            {NAV.map((n) => {
              const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
              return (
                <Link key={n.href} href={n.href} aria-current={active ? "page" : undefined}
                  className={cx("relative rounded-full px-3 py-2 text-sm transition",
                    active ? "bg-surface font-medium text-ink shadow-card" : "text-ink-2 hover:bg-surface/60")}>
                  {active && <span className="absolute left-0 top-2 bottom-2 w-[3px] rounded-full bg-accent" />}
                  {n.label}
                </Link>
              );
            })}
          </nav>
          <div className="mt-auto rounded-xl border border-line bg-surface p-3 text-xs">
            <div className="font-medium">{me.display_name}</div>
            <div className="truncate text-muted">{me.email}</div>
            {me.is_demo && <div className="mt-2 text-[11px] text-warning">Demo account · mock ssquare studio</div>}
          </div>
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex items-center justify-between border-b border-line bg-chrome px-4 py-3 md:hidden">
            <Wordmark />
            <select aria-label="Navigate" className="rounded-full border border-line bg-surface px-3 py-1 text-sm"
              value={NAV.find((n) => (n.href === "/" ? path === "/" : path.startsWith(n.href)))?.href ?? "/"}
              onChange={(e) => router.push(e.target.value)}>
              {NAV.map((n) => <option key={n.href} value={n.href}>{n.label}</option>)}
            </select>
          </header>
          <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-8 md:px-10">{children}</main>
        </div>
      </div>
    </MeCtx.Provider>
  );
}
