import { expect, test } from "@playwright/test";
import { register, startRequest, waitForRunStatus } from "./helpers";

type Rec = { template_id: string; name: string; rank: number };

test("templates: recommendations, switching to another recommended template, and the draft built from it", async ({ page }) => {
  await register(page);
  await startRequest(page);
  const v1Run = await waitForRunStatus(page, "awaiting_approval");
  await expect(page.getByTestId("approval-card")).toContainText("Proposal v1", { timeout: 30_000 });

  const snap = (await (await page.request.get(`/api/v1/runs/${v1Run.id}`)).json()).state_snapshot;
  const recs: Rec[] = snap.recommendations.recommendations;
  const selectedId: string = snap.recommendations.selected_template_id;
  const selected = recs.find((r) => r.template_id === selectedId)!;
  const other = recs.find((r) => r.template_id !== selectedId)!;
  expect(recs.length).toBeGreaterThanOrEqual(3);

  // The Templates tab shows every ranked recommendation, its source, and exactly one selected template.
  await page.getByRole("tab", { name: "Templates" }).click();
  const panel = page.getByTestId("templates-panel");
  await expect(panel.getByRole("listitem").filter({ hasText: "Source: template_documents/" })).toHaveCount(recs.length);
  await expect(panel.locator('button[aria-pressed="true"]')).toHaveCount(1);
  await expect(panel.locator('button[aria-pressed="true"]')).toContainText(`${selected.rank}. ${selected.name}`);
  await expect(page.getByTestId("approval-card")).toContainText(`from '${selected.name}'`);

  // Switch to another recommended template through Request changes: a new proposal version uses it.
  await page.getByRole("button", { name: "Request changes" }).click();
  await page.getByLabel("Template").selectOption({ label: other.name });
  await page.getByRole("button", { name: "Send changes" }).click();
  await expect(page.getByTestId("approval-card")).toContainText("Proposal v2", { timeout: 30_000 });
  await expect(page.getByTestId("approval-card")).toContainText(`from '${other.name}'`);
  await page.getByRole("tab", { name: "Templates" }).click();
  await expect(panel.locator('button[aria-pressed="true"]')).toHaveCount(1);
  await expect(panel.locator('button[aria-pressed="true"]')).toContainText(other.name);

  // Approve: the draft in the mock studio is built from the template the user switched to.
  await page.getByRole("button", { name: "Approve and create draft" }).click();
  await waitForRunStatus(page, "completed");
  await expect(page.getByTestId("handoff-card")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "View draft" }).click();
  await expect(page.getByText(`pages from ${other.template_id}`)).toBeVisible();
  const projects = (await (await page.request.get("/api/v1/projects")).json()).projects;
  expect(projects).toHaveLength(1);
  expect(projects[0].created_from_template_id).toBe(other.template_id);
});

test("templates: a switch to a template that was not recommended is refused and changes nothing", async ({ page }) => {
  await register(page);
  await startRequest(page);
  await waitForRunStatus(page, "awaiting_approval");
  await expect(page.getByTestId("approval-card")).toContainText("Proposal v1", { timeout: 30_000 });
  const [approval] = await (await page.request.get("/api/v1/approvals?status=pending")).json();
  const res = await page.request.post(`/api/v1/approvals/${approval.approval_id}/decision`, {
    headers: { "x-requested-with": "ssquare-copilot" },
    data: { decision: "request_changes", proposal_version: 1, note: "Use this one", selected_template_id: "tpl_anniversary" },
  });
  expect(res.status()).toBe(422);
  expect((await res.json()).error.code).toBe("template_not_offered");
  const [still] = await (await page.request.get("/api/v1/approvals?status=pending")).json();
  expect([still.approval_id, still.proposal_version]).toEqual([approval.approval_id, 1]);
  await page.reload();
  await expect(page.getByTestId("approval-card")).toContainText("Proposal v1");
});
