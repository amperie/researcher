import { defineConfig } from "@playwright/test";
import path from "node:path";
const ROOT = path.resolve(__dirname, "..");
const port = Number(process.env.UI_TEST_PORT || "18194");
const baseURL = `http://127.0.0.1:${port}`;
const python = process.env.PYTHON || "python";
export default defineConfig({
  testDir: "./tests",
  testMatch: "**/*.spec.ts",
  snapshotPathTemplate: "{testDir}/.visual-snapshots/{arg}{ext}",
  timeout: 45_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1, // shared disposable record/edit fixture; stable visual evidence
  retries: 0,
  reporter: [["list"], ["json", { outputFile: "../test-results/ui-results.json" }]],
  outputDir: "../test-results/ui-artifacts",
  use: {
    baseURL,
    browserName: "chromium",
    headless: true,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    locale: "en-US",
    timezoneId: "UTC",
    reducedMotion: "reduce",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : {},
  },
  webServer: {
    command: `"${python}" ui/tests/fixture_server.py`, cwd: ROOT,
    url: `${baseURL}/`, timeout: 120_000, reuseExistingServer: false,
    env: { UI_TEST_PORT: String(port), PYTHONPATH: ROOT },
    stdout: "ignore", stderr: "pipe",
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
});
