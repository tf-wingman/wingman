import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  outputDir: "../../test-results/coding",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:59425/coding/",
    launchOptions: { executablePath: "/usr/bin/chromium" },
    trace: "retain-on-failure",
  },
  webServer: {
    command:
      "npm run build -- --base=/coding/ && npm run preview -- --port 59425 --base=/coding/",
    url: "http://127.0.0.1:59425/coding/",
  },
});
