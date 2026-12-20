import { expect, type Page } from "@playwright/test";

export const GOA = "I visited Goa with my friends. Help me create a seven-slide Instagram carousel using my photos. I want a relaxed travel-diary aesthetic.";

export async function login(page: Page, email = "demo@ssquare.studio") {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("copilot-demo-2026");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);
}

export async function register(page: Page) {
  const email = `e2e-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;
  await page.goto("/login");
  await page.getByRole("button", { name: "New here? Create an account" }).click();
  await page.getByLabel("Name").fill("E2E User");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("a-very-long-password");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/$/);
  return email;
}

export async function startRequest(page: Page, text = GOA) {
  await page.goto("/copilot");
  await page.getByTestId("composer").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page).toHaveURL(/\/copilot\/[0-9a-f-]+$/);
}

export type RunSummary = {
  id: string;
  status: string;
  current_node: string | null;
  error: string | null;
  result: Record<string, unknown> | null;
};

const TERMINAL_RUN_STATUSES = new Set(["completed", "failed", "rejected", "cancelled"]);

/**
 * Waits until the conversation's latest run reaches `wanted`, read from the API rather than the page. A failed run
 * (or any other unexpected terminal status) stops the wait at once with the step and error, so a broken workflow is
 * never reported as a slow one; a run that is still going when the time is up reports the step it was on.
 */
export async function waitForRunStatus(page: Page, wanted: string, timeout = 30_000): Promise<RunSummary> {
  const conversationId = new URL(page.url()).pathname.split("/").at(-1);
  const deadline = Date.now() + timeout;
  let last: RunSummary | undefined;
  for (;;) {
    const res = await page.request.get(`/api/v1/conversations/${conversationId}/runs`);
    expect(res.ok(), `listing runs returned HTTP ${res.status()}`).toBeTruthy();
    last = ((await res.json()) as RunSummary[]).at(-1);
    if (last?.status === wanted) return last;
    if (last?.status === "failed") throw new Error(`Workflow failed at "${last.current_node}": ${last.error}`);
    if (last && TERMINAL_RUN_STATUSES.has(last.status)) {
      throw new Error(`Workflow ended in unexpected status "${last.status}" at "${last.current_node}"; expected "${wanted}"`);
    }
    if (Date.now() > deadline) {
      throw new Error(`Workflow still "${last?.status ?? "not started"}" at "${last?.current_node}" after ${timeout} ms; expected "${wanted}"`);
    }
    await page.waitForTimeout(250);
  }
}

/** Fetches the server-side persisted event history for a run to cross-check UI timeline replay. */
export async function getRunEventHistory(page: Page, runId: string): Promise<{ seq: number; id: string; type: string }[]> {
  const res = await page.request.get(`/api/v1/runs/${runId}/events/history`);
  expect(res.ok(), `fetching event history returned HTTP ${res.status()}`).toBeTruthy();
  return (await res.json()) as { seq: number; id: string; type: string }[];
}
