import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against the real stack: FastAPI + LangGraph + PostgreSQL/pgvector + Next.js.
 * Only the model provider is deterministic (mock) and the ssquare studio adapter is the mock adapter.
 */
const API_PORT = 8100;
const WEB_PORT = 3100;
const root = path.resolve(__dirname, "../..");
// Absolute, quoted executable paths so the same command works in sh and in cmd.exe on Windows.
const venvBin = path.join(root, ".venv", process.platform === "win32" ? "Scripts" : "bin");
const exe = (name: string) => `"${path.join(venvBin, name)}"`;
// Use 127.0.0.1 rather than localhost to avoid dual-stack IPv6 fallback stalls on cold DB pool connections.
// Against the Docker database from infra/docker-compose.yml, set
// E2E_DATABASE_URL=postgresql+psycopg://copilot:copilot@127.0.0.1:5433/copilot_e2e
const db = process.env.E2E_DATABASE_URL ?? "postgresql+psycopg://copilot:copilot@127.0.0.1:5432/copilot_e2e";

export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/global-setup.ts",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: { baseURL: `http://127.0.0.1:${WEB_PORT}`, trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [{ name: "chrome", use: { ...devices["Desktop Chrome"], channel: process.env.PW_CHANNEL ?? "chrome", viewport: { width: 1440, height: 1000 } } }],
  webServer: [
    {
      command: `${exe("alembic")} upgrade head && ${exe("copilot-api")} serve --port ${API_PORT}`,
      cwd: path.join(root, "services", "api"),
      url: `http://127.0.0.1:${API_PORT}/health/ready`,
      env: { APP_ENV: "test", DATABASE_URL: db, LLM_PROVIDER: "mock", EMBEDDING_PROVIDER: "hash", RATE_LIMIT_PER_MINUTE: "500", WORKFLOW_RATE_LIMIT_PER_HOUR: "500", MAX_CONCURRENT_WORKFLOWS_PER_USER: "5", REGISTRATIONS_PER_HOUR_PER_IP: "500", LOG_LEVEL: "WARNING" },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `npx next start -p ${WEB_PORT} -H 127.0.0.1`,
      url: `http://127.0.0.1:${WEB_PORT}/login`,
      env: { API_INTERNAL_URL: `http://127.0.0.1:${API_PORT}` },
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
