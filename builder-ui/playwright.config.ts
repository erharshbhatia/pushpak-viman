import { defineConfig } from "@playwright/test"

/**
 * E2E against a real engine-api on a throwaway Postgres (scripts/dev-backend.sh, started
 * first). Playwright starts the Vite dev server itself, proxying to E2E_ENGINE_API. Uses the
 * installed Google Chrome (channel "chrome"): no browser download.
 */
const port = Number(process.env.E2E_PORT ?? 5181)
const engineApi = process.env.E2E_ENGINE_API ?? "http://127.0.0.1:18110"

export default defineConfig({
  testDir: "tests/e2e",
  timeout: 90_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: "chrome",
    headless: true,
    viewport: { width: 1600, height: 1000 },
    trace: "retain-on-failure",
  },
  webServer: {
    command: `npx vite --host 127.0.0.1 --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}/`,
    env: { VITE_ENGINE_API: engineApi },
    reuseExistingServer: false,
    timeout: 60_000,
  },
})
