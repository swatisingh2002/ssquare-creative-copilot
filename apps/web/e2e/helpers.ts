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
