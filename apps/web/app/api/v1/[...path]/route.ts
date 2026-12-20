/**
 * Same-origin proxy to the FastAPI service. Keeps the session cookie first-party, streams SSE
 * responses through unbuffered, and forwards only an allow-list of headers.
 */
import type { NextRequest } from "next/server";
import { clientIp } from "@/lib/client-ip";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const maxDuration = 300;

const API = process.env.API_INTERNAL_URL ?? "http://localhost:8000";
// The browser's IP for the API's per-IP limits: the X-Forwarded-For entry appended by this app's own load
// balancer (TRUSTED_PROXY_HOPS from the right). Sent only with PROXY_SHARED_SECRET, which the API checks.
const PROXY_SECRET = process.env.PROXY_SHARED_SECRET ?? "";
const HOPS = Number(process.env.TRUSTED_PROXY_HOPS ?? "0");
const FORWARD = ["content-type", "cookie", "x-requested-with", "last-event-id", "accept", "user-agent", "authorization"];

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const url = new URL(`${API}/api/v1/${path.map(encodeURIComponent).join("/")}`);
  url.search = req.nextUrl.search;
  const headers = new Headers();
  for (const h of FORWARD) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  const ip = clientIp(req.headers.get("x-forwarded-for"), HOPS);
  if (PROXY_SECRET && ip) {
    headers.set("x-copilot-client-ip", ip);
    headers.set("x-copilot-proxy-secret", PROXY_SECRET);
  }
  const init: RequestInit & { duplex?: "half" } = { method: req.method, headers, redirect: "manual", signal: req.signal };
  if (!["GET", "HEAD"].includes(req.method)) {
    init.body = await req.arrayBuffer();
  }
  let upstream: Response;
  try {
    upstream = await fetch(url, init);
  } catch {
    return Response.json({ error: { code: "api_unreachable", message: "The Copilot API is unreachable." } }, { status: 502 });
  }
  const out = new Headers();
  for (const [k, v] of upstream.headers) {
    if (["content-type", "cache-control", "retry-after", "x-request-id", "x-accel-buffering"].includes(k)) out.set(k, v);
  }
  for (const c of upstream.headers.getSetCookie()) out.append("set-cookie", c);
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };
