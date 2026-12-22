import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:18870",
    trace: "off",
  },
  webServer: {
    command: "bash ./e2e/start-server.sh",
    url: "http://127.0.0.1:18870/api/system/status",
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
