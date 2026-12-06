import { chromium, expect } from "@playwright/test";
import { createHash, randomUUID, X509Certificate } from "node:crypto";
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
async function get(path, base = state.api) {
  const response = await fetch(`${base}/${path}`);
  expect(response.ok, `${path}: ${response.status}`).toBe(true);
  return response.json();
}
async function cards() {
  return page
    .locator("[data-task-id]")
    .evaluateAll((rows) => rows.map((row) => row.getAttribute("data-task-id")));
}
function save(result) {
  writeFileSync(
    `${state.root}/${state.phase}-browser.json`,
    JSON.stringify(result, null, 2),
  );
}
async function openTask() {
  await page.goto(`tasks/${state.task_id}`);
  await expect(page.locator(".history-entries > li")).toHaveCount(13);
  await expect(page.getByLabel("Immutable assignments")).toContainText(
    "Assignee",
  );
}
async function apply(value) {
  await page.getByLabel("Dispatch concurrency (turns)").fill(String(value));
  await page
    .getByRole("button", { name: "Review changes", exact: true })
    .click();
  await page.getByRole("button", { name: "Apply", exact: true }).click();
}
try {
  const meta = await get("meta");
  expect(meta.service).toBe("formation");
  expect(meta.api_major).toBe(1);
  const history = (await get(`tasks/${state.task_id}/history`)).items;
  const submitted = history.find((entry) => entry.kind === "submitted");
  const file = submitted.payload.attachments[0];
  const output = history.find((entry) => entry.kind === "done");
  expect(output.links.evaluated_submission_id).toBe(history.at(-3).id);

  if (state.phase === "alone" || state.phase === "remote") {
    await page.goto("projects");
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await page
      .getByRole("link", {
        name: "Two-node immutable review proof",
        exact: true,
      })
      .click();
    await expect(page.getByLabel("Project details")).toContainText(
      "Project Manager",
    );
    await page
      .getByRole("link", { name: "Open project board", exact: true })
      .click();
    await expect(
      page.getByLabel("Closed lane").locator("[data-task-id]"),
    ).toHaveCount(1);
    expect(await cards()).toEqual([state.task_id]);
    await page.locator(`[data-task-id="${state.task_id}"]`).click();
    await expect(page.locator(".history-entries > li")).toHaveCount(13);
    await expect(
      page.getByLabel("Task history", { exact: true }),
    ).toContainText(file.hash);
    await page.getByLabel("Revision (entry sequence)").fill("5");
    await page
      .getByRole("button", { name: "View revision", exact: true })
      .click();
    await expect(page.locator(".history-entries > li")).toHaveCount(5);
    await expect(page.locator(".task-heading")).toContainText(
      "Findings Submitted",
    );
    await page.reload();
    await expect(page.getByLabel("Task revision")).toContainText("Revision 5");
    await page.goto("reports");
    await expect(
      page.getByLabel("Done cohort", { exact: true }).locator("strong"),
    ).toHaveText("1");
    const report = await get("reports");
    const bucket = report.daily.find((day) => day.done_count === 1);
    expect(report.median_elapsed.value).toBeGreaterThan(0);
    await page
      .getByRole("link", { name: `View tasks for ${bucket.date}`, exact: true })
      .click();
    await expect(page.locator("[data-task-id]")).toHaveCount(1);
    expect(await cards()).toEqual([state.task_id]);
    await page.goto("commander");
    await expect(page.locator(".primary-instrument .metric-value")).toHaveText(
      "1",
    );
    await page.getByRole("link").filter({ hasText: "Working tasks" }).click();
    await expect(
      page.getByLabel("Done cohort", { exact: true }).locator("strong"),
    ).toHaveText("1");
    const snapshot = new URL(page.url()).searchParams.get("snapshot");
    const same = await get(`reports?snapshot=${snapshot}`);
    const summary = await get(`commander?snapshot=${snapshot}`);
    expect(summary.as_of).toBe(same.as_of);
    expect(summary.metrics.find((row) => row.code === "done_7d").value).toBe(
      same.cohort_size,
    );
    expect(
      summary.metrics.find((row) => row.code === "working_task_count").value,
    ).toBe(0);
    expect(new Set(commands.map((command) => command.method))).toEqual(
      new Set(["GET"]),
    );
    await page.screenshot({
      path: `${state.root}/live-reports.png`,
      fullPage: true,
    });
    await page.goto("config");
    await expect(page.getByLabel("API URL")).toHaveValue(state.api);
    const initial = await get("config");
    const original = initial.settings.find(
      (row) => row.key === "dispatch_concurrency",
    ).effective;
    await page.getByLabel("Dispatch concurrency (turns)").fill("12");
    const current = await fetch(`${state.api}/config`);
    const concurrent = await fetch(`${state.api}/config`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "If-Match": current.headers.get("ETag"),
        "Idempotency-Key": randomUUID(),
      },
      body: JSON.stringify({
        actor: { kind: "commander" },
        target: initial.target,
        changes: { dispatch_concurrency: 10 },
      }),
    });
    expect(concurrent.status).toBe(200);
    await page
      .getByRole("button", { name: "Review changes", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toContainText(meta.deployment.id);
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText(
      "Config changed since it was read",
    );
    await expect(page.getByLabel("Dispatch concurrency (turns)")).toHaveValue(
      "12",
    );
    await apply(12);
    await expect(page.locator(".success")).toHaveText(
      "Configuration applied and read back.",
    );
    const applied = await get("config");
    expect(
      applied.settings.find((row) => row.key === "dispatch_concurrency")
        .effective,
    ).toBe(12);
    await apply(original);
    await expect(page.locator(".success")).toHaveText(
      "Configuration applied and read back.",
    );
    const restored = await get("config");
    expect(
      restored.settings.find((row) => row.key === "dispatch_concurrency")
        .effective,
    ).toBe(original);
    expect(
      commands
        .filter((command) => command.method !== "GET")
        .every(
          (command) =>
            command.method === "PATCH" && command.url === `${state.api}/config`,
        ),
    ).toBe(true);
    save({
      meta,
      task_id: state.task_id,
      history_kinds: history.map((entry) => entry.kind),
      report: same,
      board_task_ids: [state.task_id],
      config_revisions: [initial.revision, applied.revision, restored.revision],
      commands,
    });
  } else if (state.phase === "connected") {
    await openTask();
    const fileLink = page
      .getByRole("link", { name: file.filename, exact: true })
      .first();
    const fileOpened = page.waitForEvent("popup");
    await fileLink.click();
    const filePage = await fileOpened;
    await expect(
      filePage.getByLabel("File details", { exact: true }),
    ).toContainText(file.hash);
    const downloading = filePage.waitForEvent("download");
    await filePage
      .getByRole("button", { name: "Download original", exact: true })
      .click();
    const download = await downloading;
    const bytes = readFileSync(await download.path());
    expect(createHash("sha256").update(bytes).digest("hex")).toBe(file.hash);
    expect(bytes.toString()).toBe("VALUE=1\n");
    const entryLink = page
      .locator(`[data-entry-id="${output.id}"]`)
      .getByRole("link", { name: "Open Conversation entry", exact: true });
    const conversationOpened = page.waitForEvent("popup");
    await entryLink.click();
    const conversationPage = await conversationOpened;
    await expect(
      conversationPage.locator(".transcript-entry.is-anchor"),
    ).toContainText("value=3");
    await expect(conversationPage).toHaveURL(
      new RegExp(`entry=${output.conversation_ref.entry_id}`),
    );
    await conversationPage.reload();
    await expect(
      conversationPage.locator(".transcript-entry.is-anchor"),
    ).toContainText("value=3");
    await filePage.screenshot({
      path: `${state.root}/live-file.png`,
      fullPage: true,
    });
    await conversationPage.screenshot({
      path: `${state.root}/live-conversation.png`,
      fullPage: true,
    });
    expect(new Set(commands.map((command) => command.method))).toEqual(
      new Set(["GET"]),
    );
    save({
      task_id: state.task_id,
      file_hash: file.hash,
      download_bytes: bytes.length,
      conversation_ref: output.conversation_ref,
      commands,
    });
  } else if (state.phase === "offline") {
    await openTask();
    for (const link of [
      page.getByRole("link", { name: file.filename, exact: true }).first(),
      page
        .getByRole("link", { name: "Open Conversation entry", exact: true })
        .first(),
    ]) {
      const opened = page.waitForEvent("popup");
      await link.click();
      const unavailable = await opened;
      await unavailable.waitForLoadState("domcontentloaded").catch(() => {});
      await expect(page.locator(".history-entries > li")).toHaveCount(13);
      await expect(
        page.getByLabel("Task history", { exact: true }),
      ).toContainText(file.hash);
      await unavailable.close();
    }
    await page.screenshot({
      path: `${state.root}/live-task-offline.png`,
      fullPage: true,
    });
    expect(new Set(commands.map((command) => command.method))).toEqual(
      new Set(["GET"]),
    );
    save({ task_id: state.task_id, retained_history_entries: 13, commands });
  } else throw new Error(`Unknown phase ${state.phase}`);
} finally {
  await context.tracing.stop({
    path: `${state.root}/${state.phase}-trace.zip`,
  });
  await browser.close();
}
