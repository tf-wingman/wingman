import { expect, test } from "@playwright/test";
import { endpoint, fixture, uuid } from "./fixture";

test("uncertain delivery is visible independently of Task status until refresh confirms it", async ({
  page,
}) => {
  const state = await fixture(page);
  const task = state.records[0].detail;
  task.dispatch_state = "uncertain";
  await page.goto(`tasks/${task.id}`);
  const notice = page.getByText(
    "Delivery unconfirmed. Automatic retries are on hold.",
  );
  await expect(notice).toBeVisible();
  await expect(page.locator(".task-heading .status")).toHaveText("Created");
  task.dispatch_state = "started";
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(notice).toHaveCount(0);
});

test("ordered test/fix rounds preserve actor roles, exact submissions, corrections and revisions", async ({
  page,
}, info) => {
  const state = await fixture(page);
  await page.goto(`tasks/${uuid(108)}`);
  const history = page.getByLabel("Task history", { exact: true });
  await expect(history.locator(".history-entries > li")).toHaveCount(16);
  const sequences = await history
    .locator(".history-entries > li > .entry-heading h3")
    .allTextContents();
  expect(
    sequences.map((text) => Number(text.match(/Entry (\d+)/)![1])),
  ).toEqual(Array.from({ length: 16 }, (_, index) => index + 1));
  const verdict = history.locator(`[data-entry-id="${uuid(808014)}"]`);
  await verdict
    .locator("summary")
    .filter({ hasText: "Evaluated submission" })
    .click();
  await expect(verdict.locator(".referenced-entry")).toContainText(
    "Accepted reconciliation.pdf",
  );
  await expect(verdict.locator(".referenced-entry")).toContainText(
    "c".repeat(64),
  );
  const findings = history.locator(`[data-entry-id="${uuid(808006)}"]`);
  await findings
    .locator("summary")
    .filter({ hasText: "Evaluated submission" })
    .click();
  await expect(findings.locator(".referenced-entry")).toContainText(
    "Ledger <signed> final.pdf",
  );
  await expect(
    history.locator(`[data-entry-id="${uuid(808008)}"] > .entry-attribution`),
  ).toContainText("Tester 9 · Fixer");
  await expect(
    history.locator(`[data-entry-id="${uuid(808010)}"] > .entry-attribution`),
  ).toContainText("Tester 9 · Tester");
  const correction = history.locator(`[data-entry-id="${uuid(808016)}"]`);
  await expect(correction).toContainText("accepted amount is 150");
  await correction.locator("summary").filter({ hasText: "Supersedes" }).click();
  await expect(correction.locator(".referenced-entry")).toContainText(
    "accepted amount is 105",
  );
  await expect(
    history.locator(`[data-entry-id="${uuid(808015)}"]`),
  ).toContainText("accepted amount is 105");
  await correction.screenshot({
    path: info.outputPath("correction-and-original.png"),
    animations: "disabled",
  });
  await page.getByLabel("Revision (entry sequence)").fill("4");
  await page
    .getByRole("button", { name: "View revision", exact: true })
    .click();
  await expect(history.locator(".history-entries > li")).toHaveCount(4);
  await expect(page.getByLabel("Effective payload")).toContainText(
    "include the tax schedule",
  );
  await expect(page.getByLabel("Task revision")).toContainText("Revision 4");
  await page.reload();
  await expect(history.locator(".history-entries > li")).toHaveCount(4);
  await page.getByRole("button", { name: "Current", exact: true }).click();
  await expect(history.locator(".history-entries > li")).toHaveCount(16);
  expect(new Set(state.methods)).toEqual(new Set(["GET"]));
});

test("history pages remain pinned to the displayed revision and an external entry UUID is reachable", async ({
  page,
}) => {
  const state = await fixture(page);
  await page.goto(`tasks/${uuid(101)}`);
  const history = page.getByLabel("Task history", { exact: true });
  await expect(history.locator(".history-entries > li")).toHaveCount(50);
  await history.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(history.locator(".history-entries > li")).toHaveCount(22);
  await expect(page).toHaveURL(/sequence=72/);
  await history
    .getByRole("button", { name: "Previous page", exact: true })
    .click();
  await expect(history.locator(".history-entries > li")).toHaveCount(50);
  await page.goto(`tasks/${uuid(101)}?entry=${uuid(801060)}`);
  await expect(page.locator("#linked-task-entry")).toContainText(
    "Entry 60 · Progress",
  );
  await expect(page.locator("#linked-task-entry")).toContainText(
    "Audit evidence row 58",
  );
  await expect(page.locator("#linked-task-entry")).toBeInViewport();
  expect(
    state.requests
      .filter((url) => url.includes("/history?"))
      .every((url) => Number(new URL(url).searchParams.get("limit")) <= 100),
  ).toBe(true);
});

test("evaluation on a later history page appears only within the selected revision", async ({
  page,
}) => {
  const state = await fixture(page);
  const task = state.records[1].detail;
  const entries = state.histories.get(task.id)!;
  const submission = entries[49];
  submission.kind = "fix_submitted";
  const verdict = entries[50];
  verdict.kind = "done";
  verdict.links.evaluated_submission_id = submission.id;
  await page.goto(`tasks/${task.id}`);
  const row = page.locator(`[data-entry-id="${submission.id}"]`);
  await row.getByText("Evaluation", { exact: true }).click();
  await expect(row.locator(".referenced-entry")).toContainText(
    "Entry 51 · Done",
  );
  await page.getByLabel("Revision (entry sequence)").fill("50");
  await page
    .getByRole("button", { name: "View revision", exact: true })
    .click();
  await row.getByText("Evaluation", { exact: true }).click();
  await expect(row).toContainText("No evaluation in this revision.");
  await expect(row.locator(".referenced-entry")).toHaveCount(0);
});

test("stop request and confirmation are separate; a historical stop cannot see later confirmation or successor", async ({
  page,
}) => {
  await fixture(page);
  await page.goto(`tasks/${uuid(112)}`);
  const stop = page.getByLabel("Task-wide stop");
  await expect(stop).toContainText("Confirmed");
  await expect(stop.locator("time")).toHaveCount(3);
  const times = await stop
    .locator("time")
    .evaluateAll((elements) =>
      elements.map((element) => element.getAttribute("datetime")),
    );
  expect(Date.parse(times[1]!) - Date.parse(times[0]!)).toBe(500);
  expect(Date.parse(times[2]!) - Date.parse(times[0]!)).toBe(43_200_000);
  await page.getByLabel("Revision (entry sequence)").fill("7");
  await page
    .getByRole("button", { name: "View revision", exact: true })
    .click();
  await expect(stop).toContainText("Not confirmed");
  await expect(page.getByRole("link", { name: "Successor task" })).toHaveCount(
    0,
  );
  await page.getByRole("button", { name: "Current", exact: true }).click();
  await page.getByRole("link", { name: "Successor task" }).click();
  await expect(page.getByLabel("Immutable assignments")).toContainText(
    "Worker 14",
  );
  await expect(
    page.getByRole("link", { name: uuid(112), exact: true }),
  ).toBeVisible();
});

test("optional external webapps can be offline without changing the local history", async ({
  page,
}) => {
  const state = await fixture(page);
  const attachments = state.records[8].detail.original_payload.attachments;
  attachments.push({
    hash: attachments[0].hash,
    filename: "Ledger #2 & copy.csv",
  });
  await page.route(`${endpoint}/meta`, (route) =>
    route.fulfill({
      json: {
        service: "formation",
        api_major: 1,
        deployment: { id: uuid(50), label: "Formation test" },
        node: null,
        public_web_bases: {
          hangar: "https://hangar.test/console",
          file_store: "https://files.test/store",
          formation: null,
        },
      },
    }),
  );
  await page
    .context()
    .route("https://files.test/**", (route) =>
      route.abort("connectionrefused"),
    );
  await page
    .context()
    .route("https://hangar.test/**", (route) =>
      route.abort("connectionrefused"),
    );
  await page.goto(`tasks/${uuid(108)}`);
  const link = page.getByRole("link", {
    name: "Open Conversation entry",
    exact: true,
  });
  await expect(link).toHaveAttribute(
    "href",
    `https://hangar.test/console/conversations/${uuid(920008)}?entry=${uuid(930008)}`,
  );
  const popupPromise = page.waitForEvent("popup");
  await link.click();
  const popup = await popupPromise;
  await popup.close();
  await expect(
    page
      .getByLabel("Task history", { exact: true })
      .locator(".history-entries > li"),
  ).toHaveCount(16);
  await expect(page.getByLabel("Original payload")).toContainText(
    "Original ledger.csv",
  );
  for (const { hash, filename } of attachments) {
    await expect(
      page
        .getByLabel("Original payload")
        .getByRole("link", { name: filename, exact: true }),
    ).toHaveAttribute(
      "href",
      `https://files.test/store/files/${hash}?filename=${encodeURIComponent(filename)}`,
    );
  }
});
