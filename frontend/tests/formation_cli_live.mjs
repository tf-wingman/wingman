// One actual browser and one installed CLI share a report snapshot and race Config.
import { chromium, expect } from "@playwright/test";
import { createHash, X509Certificate } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { createInterface } from "node:readline";

const state = JSON.parse(process.env.WINGMAN_FORMATION_ACCEPTANCE);
const certificate = new X509Certificate(readFileSync(state.certificate));
const pin = createHash("sha256")
  .update(certificate.publicKey.export({ type: "spki", format: "der" }))
  .digest("base64");
const browser = await chromium.launch({
  executablePath: "/usr/bin/chromium",
  args: [`--ignore-certificate-errors-spki-list=${pin}`],
});
const context = await browser.newContext({
  baseURL: state.web_bases.formation,
  viewport: { width: 1440, height: 1000 },
});
await context.tracing.start({ screenshots: true, snapshots: true });
const page = await context.newPage();
const commands = [];
page.on("request", (request) => {
  if (request.url().startsWith(state.api + "/"))
    commands.push({ method: request.method(), url: request.url() });
});
const input = createInterface({ input: process.stdin });
try {
  const observed = page.waitForResponse(
    (response) =>
      response.url().startsWith(state.api + "/reports?") &&
      response.status() === 200,
  );
  await page.goto(`reports?snapshot=${state.report.snapshot}`);
  const report = await (await observed).json();
  expect(report).toEqual(state.report);
  await expect(
    page.getByLabel("Done cohort", { exact: true }).locator("strong"),
  ).toHaveText("1");
  const day = report.daily.find((bucket) => bucket.done_count === 1);
  await page
    .getByRole("link", { name: `View tasks for ${day.date}`, exact: true })
    .click();
  await expect(page.locator("[data-task-id]")).toHaveCount(1);
  const ids = await page
    .locator("[data-task-id]")
    .evaluateAll((rows) => rows.map((row) => row.getAttribute("data-task-id")));
  expect(ids).toEqual(state.task_ids);
  expect(new URL(page.url()).searchParams.get("snapshot")).toBe(
    report.snapshot,
  );
  await page.screenshot({
    path: `${state.root}/same-snapshot-web.png`,
    fullPage: true,
  });
  expect(commands.every((command) => command.method === "GET")).toBe(true);
  await page.goto("config");
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toBeVisible();
  process.stdout.write(
    JSON.stringify({ ready: true, report, task_ids: ids }) + "\n",
  );
  for await (const line of input) {
    const command = JSON.parse(line);
    if (command.action === "apply") {
      await page
        .getByLabel("Dispatch concurrency (turns)")
        .fill(String(command.value));
      await page
        .getByRole("button", { name: "Review changes", exact: true })
        .click();
      await page.getByRole("button", { name: "Apply", exact: true }).click();
      await expect(page.locator(".success")).toHaveText(
        "Configuration applied and read back.",
      );
      process.stdout.write(JSON.stringify({ applied: command.value }) + "\n");
    } else if (command.action === "close") {
      writeFileSync(
        `${state.root}/browser.json`,
        JSON.stringify({ report, task_ids: ids, commands }, null, 2),
      );
      break;
    } else throw new Error(`Unknown command ${command.action}`);
  }
} finally {
  input.close();
  await context.tracing.stop({ path: `${state.root}/browser-trace.zip` });
  await browser.close();
}
