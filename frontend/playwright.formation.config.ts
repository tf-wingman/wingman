import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests/formation",
  outputDir: "test-results/formation",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:59424/formation-console/",
    viewport: { width: 1440, height: 1000 },
    launchOptions: { executablePath: "/usr/bin/chromium" },
    trace: "retain-on-failure",
  },
  webServer: {
    command:
      "npm run build --workspace @wingman/formation-web -- --base=/formation-console/ && npm run preview --workspace @wingman/formation-web -- --port 59424 --base=/formation-console/",
    url: "http://127.0.0.1:59424/formation-console/",
    timeout: 60000,
  },
});
