import type { FullConfig } from "@playwright/test";

const API_URL = process.env.E2E_API_URL ?? "http://127.0.0.1:8100";

async function waitFor<T>(label: string, fn: () => Promise<T>, timeoutMs = 30_000): Promise<T> {
  const deadline = Date.now() + timeoutMs;
  let lastError: unknown;
  while (Date.now() < deadline) {
    try {
      return await fn();
    } catch (err) {
      lastError = err;
      await new Promise((r) => setTimeout(r, 200));
    }
  }
  throw new Error(`Cold-start readiness check failed for ${label}: ${String(lastError)}`);
}

/**
 * Deterministic readiness and warm-up check executed after webServer starts and before test #1.
 * Verifies the API is fully indexed (not merely listening), warms the Next.js routes used by the
 * full workflow, and confirms the same-origin /api/v1 proxy reaches FastAPI.
 */
export default async function globalSetup(config: FullConfig): Promise<void> {
  const webUrl = (config.projects[0]?.use?.baseURL as string | undefined) ?? "http://127.0.0.1:3100";

  await waitFor("API /health/ready (indexed catalogue)", async () => {
    const res = await fetch(`${API_URL}/health/ready`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const body = (await res.json()) as { status?: string; indexed_documents?: number; database?: string };
    if (body.status !== "ready" || body.database !== "ok" || !body.indexed_documents) {
      throw new Error(`API not ready: ${JSON.stringify(body)}`);
    }
  });

  await waitFor("web proxy /api/v1/me -> API", async () => {
    const res = await fetch(`${webUrl}/api/v1/me`, { headers: { accept: "application/json" } });
    // Unauthenticated probe must reach FastAPI (401), never stop at the proxy (502 api_unreachable).
    if (res.status !== 401) throw new Error(`expected HTTP 401 via proxy, got ${res.status}`);
  });

  for (const route of ["/login", "/copilot", "/copilot/00000000-0000-0000-0000-000000000000"]) {
    await waitFor(`web route ${route}`, async () => {
      const res = await fetch(`${webUrl}${route}`, { redirect: "manual" });
      if (![200, 302, 303, 307, 308].includes(res.status)) {
        throw new Error(`HTTP ${res.status}`);
      }
    });
  }
}

