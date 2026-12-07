import { defineConfig } from "@playwright/test";
import { createHash, X509Certificate } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const directory =
  process.env.WINGMAN_WEB_TEST_DIR || "/srv/build/wingman-implementation/web";
const certificate = new X509Certificate(
  readFileSync(`${directory}/certificate.pem`),
);
const pin = createHash("sha256")
  .update(certificate.publicKey.export({ type: "spki", format: "der" }))
  .digest("base64");

export default defineConfig({
  testDir: "tests",
  testIgnore: ["**/hangar/**", "**/formation/**"],
  outputDir: "test-results/file-store",
  workers: 1,
  fullyParallel: false,
  use: {
    baseURL: "http://127.0.0.1:59413/console/",
    viewport: { width: 1440, height: 1000 },
    launchOptions: {
      executablePath: "/usr/bin/chromium",
      args: [`--ignore-certificate-errors-spki-list=${pin}`],
    },
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `"${resolve("../backend/.venv/bin/python")}" tests/live_file_store.py`,
      url: "https://127.0.0.1:59412/files-api/health/ready",
      ignoreHTTPSErrors: true,
      timeout: 60000,
    },
    {
      command:
        "npm run build --workspace @wingman/file-store-web -- --base=/console/ && npm run preview --workspace @wingman/file-store-web -- --port 59413 --base=/console/",
      url: "http://127.0.0.1:59413/console/",
      timeout: 60000,
    },
  ],
});
