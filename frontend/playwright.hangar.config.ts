import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests/hangar",
  outputDir: "test-results/hangar",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:59423/hangar-console/",
    viewport: { width: 1440, height: 1000 },
    launchOptions: { executablePath: "/usr/bin/chromium" },
    trace: "retain-on-failure",
  },
  webServer: {
    command:
      "npm run build --workspace @wingman/hangar-web -- --base=/hangar-console/ && npm run preview --workspace @wingman/hangar-web -- --port 59423 --base=/hangar-console/",
    url: "http://127.0.0.1:59423/hangar-console/",
    timeout: 60000,
  },
});
