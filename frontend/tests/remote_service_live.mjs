// Actual service reads and reversible Config from a separate browser host.
import { chromium, expect } from "@playwright/test";
import { createHash, X509Certificate } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";

const state = JSON.parse(process.env.WINGMAN_FORMATION_ACCEPTANCE);
const certificate = new X509Certificate(readFileSync(state.certificate));
const pin = createHash("sha256")
  .update(certificate.publicKey.export({ type: "spki", format: "der" }))
  .digest("base64");
const browser = await chromium.launch({
  executablePath: process.env.WINGMAN_BROWSER_EXECUTABLE || "/usr/bin/chromium",
  args: [`--ignore-certificate-errors-spki-list=${pin}`],
});
const context = await browser.newContext({
  baseURL: state.web_bases[state.service],
  viewport: { width: 1440, height: 1000 },
});
await context.tracing.start({ screenshots: true, snapshots: true });
const page = await context.newPage();
const commands = [];
page.on("request", (request) => {
  if (request.url().startsWith(state.api + "/"))
    commands.push({ method: request.method(), url: request.url() });
});
async function get(path) {
  const response = await fetch(`${state.api}/${path}`);
  expect(response.ok, `${path}: ${response.status}`).toBe(true);
  return response.json();
}
async function apply(input, value) {
  await input.fill(String(value));
  await page
    .getByRole("button", { name: "Review changes", exact: true })
    .click();
  await page.getByRole("button", { name: "Apply", exact: true }).click();
  await expect(page.locator(".success")).toHaveText(
    "Configuration applied and read back.",
  );
}
try {
  const meta = await get("meta");
  expect(meta.service).toBe(state.service);
  expect(meta.api_major).toBe(1);
  let proof;
  if (state.service === "hangar") {
    await page.goto("nodes");
    await expect(page.locator("tbody tr")).toHaveCount(2);
    const entries = await get(`conversations/${state.conversation_id}/entries`);
    const done = entries.items.find(
      (entry) => entry.kind === "result" && entry.text.includes("value=3"),
    );
    expect(done).toBeTruthy();
    await page.goto(`conversations/${state.conversation_id}?entry=${done.id}`);
    await expect(page.locator(".transcript-entry.is-anchor")).toContainText(
      "value=3",
    );
    await expect(page.locator(".transcript-entry.is-anchor")).toContainText(
      state.task_id,
    );
    await page.reload();
    await expect(page.locator(".transcript-entry.is-anchor")).toContainText(
      "value=3",
    );
    proof = {
      conversation_id: state.conversation_id,
      entry_id: done.id,
      task_id: state.task_id,
    };
  } else if (state.service === "file_store") {
    const bytes = Buffer.from("VALUE=1\n");
    const hash = createHash("sha256").update(bytes).digest("hex");
    await page.goto(`files/${hash}?filename=candidate.txt`);
    await expect(
      page.getByLabel("File details", { exact: true }),
    ).toContainText(hash);
    const downloading = page.waitForEvent("download");
    await page
      .getByRole("button", { name: "Download original", exact: true })
      .click();
    const download = await downloading;
    expect(download.suggestedFilename()).toBe("candidate.txt");
    expect(readFileSync(await download.path())).toEqual(bytes);
    await page.reload();
    await expect(
      page.getByLabel("File details", { exact: true }),
    ).toContainText(hash);
    proof = {
      hash,
      filename: download.suggestedFilename(),
      bytes: bytes.length,
    };
  } else throw new Error(`Unexpected service ${state.service}`);
  const commander = await get("commander");
  await page.goto("commander");
  const primary = page.locator(".primary-instrument");
  if (state.service === "hangar") {
    const total = commander.metrics.find(
      (metric) => metric.code === "total_tokens_7d",
    );
    expect(total.eligible_count).toBe(6);
    await expect(primary).toContainText(
      `${total.reporting_count}/${total.eligible_count} turns reporting`,
    );
  } else {
    expect(
      commander.metrics.find((metric) => metric.code === "object_count").value,
    ).toBe(3);
    await expect(primary).toContainText("3");
  }
  await page.screenshot({
    path: `${state.root}/remote-view.png`,
    fullPage: true,
  });
  expect(
    commands.every((command) => ["GET", "HEAD"].includes(command.method)),
  ).toBe(true);
  const target = state.service === "hangar" ? `?node_id=${state.node_id}` : "";
  const initial = await get("config" + target);
  const key =
    state.service === "hangar" ? "heartbeat_interval" : "preview_byte_cap";
  const original = initial.settings.find(
    (setting) => setting.key === key,
  ).effective;
  await page.goto("config" + target);
  await expect(page.getByLabel("API URL")).toHaveValue(state.api);
  const input = page.getByLabel(
    state.service === "hangar"
      ? "Heartbeat interval (seconds)"
      : "Preview limit (bytes)",
  );
  const changed =
    state.service === "hangar"
      ? original === 3
        ? 2
        : 3
      : original === 32768
        ? 65536
        : 32768;
  await apply(input, changed);
  const applied = await get("config" + target);
  expect(applied.revision).toBe(initial.revision + 1);
  expect(
    applied.settings.find((setting) => setting.key === key).effective,
  ).toBe(changed);
  await apply(input, original);
  await page.reload();
  await expect(input).toHaveValue(String(original));
  const restored = await get("config" + target);
  expect(restored.revision).toBe(applied.revision + 1);
  expect(
    restored.settings.find((setting) => setting.key === key).effective,
  ).toBe(original);
  expect(
    commands
      .filter((command) => !["GET", "HEAD"].includes(command.method))
      .every(
        (command) =>
          command.method === "PATCH" &&
          new URL(command.url).pathname.endsWith("/config"),
      ),
  ).toBe(true);
  writeFileSync(
    `${state.root}/remote-browser.json`,
    JSON.stringify(
      {
        meta,
        proof,
        commander,
        config_revisions: [
          initial.revision,
          applied.revision,
          restored.revision,
        ],
        commands,
      },
      null,
      2,
    ),
  );
} finally {
  await context.tracing.stop({ path: `${state.root}/remote-trace.zip` });
  await browser.close();
}
