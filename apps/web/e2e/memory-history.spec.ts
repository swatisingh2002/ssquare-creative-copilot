import { expect, test } from "@playwright/test";
import { register, startRequest } from "./helpers";

test("memory: add, edit, delete and disable personalisation", async ({ page }) => {
  await register(page);
  await page.goto("/memory");
  await page.getByLabel("Key").fill("favourite_look");
  await page.getByLabel("Value").fill("retro zine");
  await page.getByRole("button", { name: "Add" }).click();
  const list = page.getByTestId("memory-list");
  await expect(list).toContainText("retro zine");
  await list.getByRole("button", { name: "Edit" }).click();
  await list.getByLabel("Value").fill("retro");
  await list.getByRole("button", { name: "Save" }).click();
  await expect(list).toContainText("retro");
  await page.getByTestId("toggle-personalisation").click();
  await expect(page.getByText("Saved preferences are ignored.")).toBeVisible();
  await page.getByRole("button", { name: "Delete favourite_look" }).click();
  await expect(page.getByText("No saved preferences")).toBeVisible();
});

test("memory saved from chat appears on the memory page", async ({ page }) => {
  await register(page);
  await startRequest(page, "Please remember that I prefer minimal designs in pastel colours");
  await expect(page.getByTestId("messages")).toContainText("Saved:", { timeout: 20_000 });
  await page.goto("/memory");
  await expect(page.getByTestId("memory-list")).toContainText("pastel");
});

test("conversation history lists and deletes conversations", async ({ page }) => {
  await register(page);
  await startRequest(page, "What can you do?");
  await expect(page.getByTestId("messages")).toContainText("ssquare Creative Copilot", { timeout: 20_000 });
  await page.goto("/history");
  await expect(page.getByTestId("history-list")).toContainText("What can you do?");
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByText("No history yet")).toBeVisible();
});

test("signed-out users are sent to login", async ({ page }) => {
  await page.goto("/approvals");
  await expect(page).toHaveURL(/\/login\?next=%2Fapprovals/);
});

test("guest session starts a private workspace", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Try it as a guest" }).click();
  await expect(page).toHaveURL(/\/copilot/);
  await page.goto("/history");
  await expect(page.getByText("No history yet")).toBeVisible();
});
