import { defineConfig } from "@playwright/test";

const port = process.env.WINGMAN_TRANSPORT_TEST_PORT || "58513";

export default defineConfig({
  testDir: "tests",
  testMatch: "transport.spec.ts",
  outputDir: "test-results/transport",
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}/`,
    launchOptions: { executablePath: "/usr/bin/chromium" },
  },
  webServer: {
    // The local File Store webapp may already be running from this checkout.
    command: `npm run dev --workspace @wingman/file-store-web -- --port ${port} --strictPort --bypass-lock`,
    url: `http://127.0.0.1:${port}/`,
    timeout: 30000,
  },
});
