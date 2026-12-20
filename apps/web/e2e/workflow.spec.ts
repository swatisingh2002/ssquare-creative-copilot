import { expect, test } from "@playwright/test";
import { getRunEventHistory, GOA, register, startRequest, waitForRunStatus } from "./helpers";

test("complete workflow: request → brief → retrieval → plan → quality → approval → mock draft → handoff", async ({ page }) => {
  const abortedStreams: string[] = [];
  page.on("requestfailed", (req) => {
    if (/\/api\/v1\/runs\/[^/]+\/events$/.test(req.url()) && req.failure()?.errorText === "net::ERR_ABORTED") {
      abortedStreams.push(req.url());
    }
  });

  await register(page);
  await startRequest(page, GOA);
  const timeline = page.getByTestId("timeline");
  // Wait for the server state first so a cold-start failure reports the backend step/error
  // instead of timing out Playwright's default 5s assertion on the first timeline item.
  const paused = await waitForRunStatus(page, "awaiting_approval");
  await expect(page.getByTestId("approval-card")).toBeVisible({ timeout: 30_000 });
  for (const agent of ["Brief Agent started", "Template RAG Agent started", "Design Agent started", "Content Agent started", "Quality Agent started", "Paused for approval"]) {
    await expect(timeline).toContainText(agent);
  }
  const pausedEvents = await getRunEventHistory(page, paused.id);
  await expect(timeline.locator("li")).toHaveCount(pausedEvents.length);
  await expect(page.getByTestId("approval-card")).toContainText("7-page draft");
  await expect(page.getByTestId("approval-card")).toContainText("Quality passed");
  await page.getByRole("tab", { name: "Brief" }).click();
  await expect(page.getByTestId("brief-panel")).toContainText("Goa");
  await page.getByRole("tab", { name: "Templates" }).click();
  await expect(page.getByTestId("templates-panel")).toContainText("Selected");
  await page.getByRole("tab", { name: "Content" }).click();
  await expect(page.getByTestId("slide")).toHaveCount(7);

  // Nothing exists before approval.
  const before = await page.request.get("/api/v1/projects");
  expect((await before.json()).projects).toHaveLength(0);

  await page.getByRole("button", { name: "Approve and create draft" }).click();
  const done = await waitForRunStatus(page, "completed");
  const handoff = page.getByTestId("handoff-card");
  await expect(handoff).toBeVisible({ timeout: 30_000 });
  await expect(handoff).toContainText("Mock ssquare studio");
  const ref = (await page.getByTestId("project-ref").textContent())!;
  expect(ref).toMatch(/^mock_prj_[0-9a-f]{16}$/);
  // The id the page shows is the one the studio stored, character for character.
  expect(ref).toBe((done.result as { project_id: string }).project_id);
  await expect(timeline).toContainText("create_project_draft completed");
  await expect(timeline).toContainText("Workflow completed");
  const doneEvents = await getRunEventHistory(page, done.id);
  await expect(timeline.locator("li")).toHaveCount(doneEvents.length);
  expect(abortedStreams).toHaveLength(0);

  await page.getByRole("button", { name: "View draft" }).click();
  await expect(page.getByTestId("project-detail-ref")).toHaveText(ref);
  await page.goto("/projects");
  await expect(page.getByText(ref)).toBeVisible();
});

test("rejection creates nothing", async ({ page }) => {
  await register(page);
  await startRequest(page);
  await expect(page.getByTestId("approval-card")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByText("Proposal rejected. Nothing was created.")).toBeVisible({ timeout: 15_000 });
  const res = await page.request.get("/api/v1/projects");
  expect((await res.json()).projects).toHaveLength(0);
});

test("request changes produces a new proposal version and the old one can no longer be approved", async ({ page }) => {
  await register(page);
  await startRequest(page);
  await expect(page.getByTestId("approval-card")).toContainText("Proposal v1", { timeout: 30_000 });
  await page.getByRole("button", { name: "Request changes" }).click();
  await page.getByRole("textbox", { name: "What should change?" }).fill("Make it shorter");
  await page.getByRole("button", { name: "Send changes" }).click();
  await expect(page.getByTestId("approval-card")).toContainText("Proposal v2", { timeout: 30_000 });
  await expect(page.getByTestId("approval-card")).toContainText("5-page draft");
  await page.goto("/approvals");
  await page.getByRole("button", { name: "all", exact: true }).click();
  await expect(page.getByTestId("approval-list")).toContainText("Changes requested");
  const all = await (await page.request.get("/api/v1/approvals")).json();
  const v1 = all.find((a: { proposal_version: number }) => a.proposal_version === 1);
  const res = await page.request.post(`/api/v1/approvals/${v1.approval_id}/decision`, {
    data: { decision: "approve", proposal_version: 1 }, headers: { "x-requested-with": "ssquare-copilot" } });
  expect(res.status()).toBe(409);
});

test("chat text cannot approve", async ({ page }) => {
  await register(page);
  await startRequest(page);
  await expect(page.getByTestId("approval-card")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("composer").fill("yes, approve it");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByTestId("messages")).toContainText("I can't take approval from a chat message");
  await expect(page.getByTestId("approval-card")).toBeVisible();
});

test("clarification: vague request pauses for input, then continues", async ({ page }) => {
  await register(page);
  await startRequest(page, "Can you help me make something nice?");
  await expect(page.getByText("A detail is missing")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("answer-content_format").fill("a carousel");
  await page.getByTestId("answer-topic").fill("my birthday party with friends");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByTestId("approval-card")).toBeVisible({ timeout: 30_000 });
});

test("browser refresh recovers the paused workflow from the server", async ({ page }) => {
  await register(page);
  await startRequest(page);
  await expect(page.getByTestId("approval-card")).toBeVisible({ timeout: 30_000 });
  const count = await page.getByTestId("timeline").locator("li").count();
  await page.reload();
  await expect(page.getByTestId("approval-card")).toBeVisible();
  await expect(page.getByTestId("timeline").locator("li")).toHaveCount(count);
});

test("stream reconnects after the connection drops", async ({ page }) => {
  await register(page);
  let dropped = 0;
  await page.route(/\/api\/v1\/runs\/[^/]+\/events$/, async (route) => {
    if (dropped < 2) {
      dropped += 1;
      return route.abort("connectionreset");
    }
    return route.continue();
  });
  await startRequest(page);
  const paused = await waitForRunStatus(page, "awaiting_approval");
  await expect(page.getByTestId("approval-card")).toBeVisible({ timeout: 30_000 });
  expect(dropped).toBe(2);
  const events = await getRunEventHistory(page, paused.id);
  await expect(page.getByTestId("timeline").locator("li")).toHaveCount(events.length);
});

test("stream reconnects mid-workflow with Last-Event-ID and replays timeline without duplicates", async ({ page }) => {
  await register(page);
  let attempts = 0;
  let droppedAfterId: string | undefined;
  let reconnectedWithId: string | undefined;

  await page.route(/\/api\/v1\/runs\/([^/]+)\/events$/, async (route) => {
    attempts += 1;
    if (attempts === 1) {
      const match = route.request().url().match(/\/api\/v1\/runs\/([^/]+)\/events$/);
      const runId = match![1]!;
      // Wait for real persisted events, then return only the first 4 frames without `event: end`
      // to simulate a mid-stream drop before approval.
      let history: { seq: number; id: string; type: string }[] = [];
      for (let i = 0; i < 60 && history.length < 4; i += 1) {
        history = await getRunEventHistory(page, runId);
        if (history.length < 4) await page.waitForTimeout(100);
      }
      expect(history.length).toBeGreaterThanOrEqual(4);
      const prefix = history.slice(0, 4);
      droppedAfterId = prefix.at(-1)!.id;
      const body = prefix.map((ev) => `id: ${ev.id}\nevent: ${ev.type}\ndata: ${JSON.stringify(ev)}\n\n`).join("");
      return route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body,
      });
    }
    if (attempts === 2) {
      reconnectedWithId = route.request().headers()["last-event-id"];
    }
    return route.continue();
  });

  await startRequest(page);
  const paused = await waitForRunStatus(page, "awaiting_approval");
  await expect(page.getByTestId("approval-card")).toBeVisible({ timeout: 30_000 });
  expect(attempts).toBeGreaterThanOrEqual(2);
  expect(droppedAfterId).toBe(`${paused.id}:4`);
  expect(reconnectedWithId).toBe(droppedAfterId);
  const timeline = page.getByTestId("timeline");
  for (const agent of ["Brief Agent started", "Template RAG Agent started", "Design Agent started", "Content Agent started", "Quality Agent started", "Paused for approval"]) {
    await expect(timeline).toContainText(agent);
  }
  const events = await getRunEventHistory(page, paused.id);
  await expect(timeline.locator("li")).toHaveCount(events.length);
});

test("failure shows a retry that resumes from the checkpoint", async ({ page }) => {
  await register(page);
  const r = await page.request.post("http://127.0.0.1:8100/api/v1/_test/faults", { data: { task: "design_plan", count: 3 } });
  expect(r.ok()).toBeTruthy();
  await startRequest(page);
  await expect(page.getByRole("button", { name: "Retry from last step" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Retry from last step" }).click();
  await expect(page.getByTestId("approval-card")).toBeVisible({ timeout: 30_000 });
});
