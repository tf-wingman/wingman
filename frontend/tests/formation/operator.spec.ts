import { expect, test, type Page } from "@playwright/test";
import { operatorFixture } from "./operator-fixture";
import { uuid } from "./fixture";

async function apply(page: Page, value: string) {
  await page.getByLabel("Dispatch concurrency (turns)").fill(value);
  await page
    .getByRole("button", { name: "Review changes", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toContainText(uuid(50));
  await expect(page.getByRole("dialog")).toContainText("formation");
  await page.getByRole("button", { name: "Apply", exact: true }).click();
}

test("Formation Config retains a conflicting draft and replays exactly one accepted write after a lost response", async ({
  page,
}) => {
  const state = await operatorFixture(page);
  await page.goto("config");
  const input = page.getByLabel("Dispatch concurrency (turns)");
  await expect(input).toHaveValue("8");
  state.conflict = true;
  await apply(page, "12");
  await expect(page.getByRole("alert")).toContainText(
    "Config changed since it was read",
  );
  await expect(input).toHaveValue("12");
  await apply(page, "12");
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("Configuration applied and read back");
  state.lost = true;
  await apply(page, "14");
  await expect(
    page.getByRole("button", { name: "Retry update", exact: true }),
  ).toBeVisible();
  await expect(input).toBeDisabled();
  await page.getByRole("button", { name: "Retry update", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("Configuration applied and read back");
  expect(state.writes.at(-1)).toEqual(state.writes.at(-2));
  expect(state.applied).toBe(2);
  await expect(page.getByLabel("Database connection")).toHaveText("Configured");
});

test("an accepted Config write stays locked until its revision and values are read back, without resending the PATCH", async ({
  page,
}) => {
  const state = await operatorFixture(page);
  await page.goto("config");
  state.staleRead = true;
  await apply(page, "16");
  await expect(page.getByRole("alert")).toContainText(
    "effective revision could not be confirmed",
  );
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toBeDisabled();
  await page.getByRole("link", { name: "Board", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText(
    "Finish configuration update",
  );
  await expect(
    page.getByRole("button", { name: "Discard and leave", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Keep editing", exact: true }).click();
  state.staleRead = false;
  state.wrongValue = true;
  await page
    .getByRole("button", { name: "Retry readback", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText(
    "saved values could not be confirmed",
  );
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toHaveCount(0);
  state.wrongValue = false;
  await page
    .getByRole("button", { name: "Retry readback", exact: true })
    .click();
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("Configuration applied and read back");
  expect(state.writes).toHaveLength(1);
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toHaveValue(
    "16",
  );
});

test("Config rejects another target on initial read, acknowledgement and accepted readback", async ({
  page,
}) => {
  const state = await operatorFixture(page);
  state.wrongRead = true;
  await page.goto("config");
  await expect(page.getByRole("alert")).toContainText("different target");
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toHaveCount(0);
  state.wrongRead = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  state.wrongAck = true;
  await apply(page, "16");
  await expect(page.getByRole("alert")).toContainText(
    "acknowledgement belongs to a different target",
  );
  await page.getByRole("button", { name: "Retry update", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("Configuration applied and read back");
  expect(state.writes[0]).toEqual(state.writes[1]);
  state.wrongRead = true;
  await apply(page, "17");
  await expect(page.getByRole("alert")).toContainText("different target");
  state.wrongRead = false;
  await page
    .getByRole("button", { name: "Retry readback", exact: true })
    .click();
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("Configuration applied and read back");
  expect(state.writes).toHaveLength(3);
});

test("pending application reuses its command; failed accepted readback retries only the read", async ({
  page,
}) => {
  const state = await operatorFixture(page);
  await page.goto("config");
  state.pendingOnce = true;
  await apply(page, "12");
  await expect(
    page.getByRole("button", { name: "Retry update", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Retry update", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("Configuration applied and read back");
  expect(state.writes[0]).toEqual(state.writes[1]);
  state.readFailure = true;
  await apply(page, "16");
  await expect(page.getByRole("alert")).toContainText(
    "Config readback temporarily unavailable",
  );
  state.readFailure = false;
  await page
    .getByRole("button", { name: "Retry readback", exact: true })
    .click();
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("Configuration applied and read back");
  expect(state.writes).toHaveLength(3);
  expect(state.applied).toBe(2);
});

test("a newer accepted readback labels superseded values instead of claiming the requested value is current", async ({
  page,
}) => {
  const state = await operatorFixture(page);
  await page.goto("config");
  state.supersede = true;
  await apply(page, "16");
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("supersedes");
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toHaveValue(
    "9",
  );
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toBeEnabled();
  expect(state.writes).toHaveLength(1);
});

test("Config requires an exposed revision tag on its initial read and accepted readback", async ({
  page,
}) => {
  const state = await operatorFixture(page);
  state.missingTag = true;
  await page.goto("config");
  await expect(page.getByRole("alert")).toContainText("no revision tag");
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toHaveCount(0);
  state.missingTag = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toHaveValue(
    "8",
  );
  state.missingTag = true;
  await apply(page, "16");
  await expect(page.getByRole("alert")).toContainText(
    "readback has no revision tag",
  );
  await expect(page.getByLabel("Dispatch concurrency (turns)")).toBeDisabled();
  state.missingTag = false;
  await page
    .getByRole("button", { name: "Retry readback", exact: true })
    .click();
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration" }),
  ).toContainText("applied and read back");
  expect(state.writes).toHaveLength(1);
});
