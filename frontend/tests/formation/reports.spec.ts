import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { fixture, nodes, uuid } from "./fixture";

test("Done cohort median includes a pause and excludes Failed; daily and status drill-downs retain their snapshot", async ({
  page,
}) => {
  const state = await fixture(page);
  const done = state.records.filter((row) => row.first_done_at);
  expect(
    done.map(
      (row) =>
        (Date.parse(row.first_done_at!) - Date.parse(row.created_at)) / 1000,
    ),
  ).toEqual([3600, 10800]);
  const paused = state.histories.get(uuid(168))!;
  expect(paused.some((entry) => entry.kind === "paused")).toBe(true);
  expect(
    Date.parse(paused.find((entry) => entry.kind === "resumed")!.at),
  ).toBeGreaterThan(
    Date.parse(paused.find((entry) => entry.kind === "paused")!.at),
  );
  expect(
    state.records.find((row) => row.card.status === "failed")!.first_done_at,
  ).toBeNull();
  await page.goto("reports");
  await expect(
    page.getByLabel("Done cohort", { exact: true }).locator("strong"),
  ).toHaveText("2");
  await expect(
    page.getByLabel("Median elapsed time", { exact: true }).locator("strong"),
  ).toHaveText("2h");
  await expect(page.getByLabel("From (UTC, inclusive)")).toHaveValue(
    "2026-12-01",
  );
  await expect(page.getByLabel("Until (UTC, exclusive)")).toHaveValue(
    "2026-12-08",
  );
  const snapshot = [...state.snapshots.keys()][0];
  const first = page.getByRole("link", {
    name: /1 Done on 2026-12-02$/,
  });
  await expect(first).not.toHaveAttribute("href", /null/);
  await first.click();
  await expect(page.locator("[data-task-id]")).toHaveCount(1);
  await expect(page.locator("[data-task-id]")).toHaveAttribute(
    "data-task-id",
    uuid(108),
  );
  await expect(page).toHaveURL(new RegExp(`snapshot=${snapshot}`));
  await page.goBack();
  await page
    .getByRole("link", { name: "View tasks for 2026-12-03", exact: true })
    .click();
  await expect(page.locator("[data-task-id]")).toHaveCount(1);
  await expect(page.locator("[data-task-id]")).toHaveAttribute(
    "data-task-id",
    uuid(168),
  );
  await page.goBack();
  state.records[0].card.status = "in_progress";
  await page.getByRole("link", { name: /Created\s*56 tasks$/ }).click();
  await expect(
    page.getByLabel("Queue lane").getByLabel("56 tasks", { exact: true }),
  ).toBeVisible();
  expect([...state.snapshots.keys()]).toEqual([snapshot]);
  expect(new Set(state.methods)).toEqual(new Set(["GET"]));
});

test("an empty completion range has no median while current status counts remain independent", async ({
  page,
}) => {
  await fixture(page);
  await page.goto("reports?from_date=2026-12-04&until_date=2026-12-05");
  await expect(
    page.getByLabel("Done cohort", { exact: true }).locator("strong"),
  ).toHaveText("0");
  await expect(
    page.getByLabel("Median elapsed time", { exact: true }).locator("strong"),
  ).toHaveText("—");
  await expect(
    page.getByText("No tasks reached Done in this range.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: /Done\s*2 tasks$/ }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: /Failed\s*1 tasks$/ }),
  ).toBeVisible();
  await page.getByRole("link", { name: /0 Done on 2026-12-04$/ }).click();
  await expect(page.locator("[data-task-id]")).toHaveCount(0);
});

test("report assignment filters share the board's same-role/node meaning and dates survive reload", async ({
  page,
}) => {
  await fixture(page);
  await page.goto("reports");
  await page
    .getByLabel("Participant", { exact: true })
    .selectOption(uuid(1680));
  await page.getByLabel("Role", { exact: true }).selectOption("assignee");
  await page
    .getByLabel("Assignment node", { exact: true })
    .selectOption(nodes[0].id);
  await page
    .getByRole("button", { name: "Apply report filters", exact: true })
    .click();
  await expect(
    page.getByLabel("Median elapsed time", { exact: true }).locator("strong"),
  ).toHaveText("3h");
  await expect(
    page.getByLabel("Done cohort", { exact: true }).locator("strong"),
  ).toHaveText("1");
  await page.reload();
  await expect(page.getByLabel("Participant", { exact: true })).toHaveValue(
    uuid(1680),
  );
  await page.getByLabel("Role", { exact: true }).selectOption("tester");
  await page
    .getByRole("button", { name: "Apply report filters", exact: true })
    .click();
  await expect(
    page.getByLabel("Done cohort", { exact: true }).locator("strong"),
  ).toHaveText("0");
});

test("invalid ranges stay editable, a failed refresh retains data, and an expired snapshot can be replaced", async ({
  page,
}) => {
  const state = await fixture(page);
  await page.goto("reports");
  await page.getByLabel("Until (UTC, exclusive)").fill("2026-12-01");
  const reads = state.requests.filter((url) =>
    url.includes("/reports?"),
  ).length;
  await page
    .getByRole("button", { name: "Apply report filters", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText(
    "end date after the start",
  );
  expect(state.requests.filter((url) => url.includes("/reports?")).length).toBe(
    reads,
  );
  await page.getByLabel("Until (UTC, exclusive)").fill("2026-12-08");
  const filteredRead = page.waitForResponse((response) =>
    response
      .url()
      .includes("/reports?from_date=2026-12-01&until_date=2026-12-08"),
  );
  await page
    .getByRole("button", { name: "Apply report filters", exact: true })
    .click();
  expect((await filteredRead).status()).toBe(200);
  await expect(
    page.getByRole("button", { name: "Refresh", exact: true }),
  ).toBeEnabled();
  state.failReport = true;
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Reports temporarily unavailable",
  );
  await expect(
    page.getByLabel("Median elapsed time", { exact: true }).locator("strong"),
  ).toHaveText("2h");
  state.failReport = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  const snapshot = [...state.snapshots.keys()].at(-1)!;
  state.expiredSnapshots.add(snapshot);
  await page.goto("reports?snapshot=" + snapshot);
  await expect(page.getByRole("alert").first()).toContainText(
    "Task snapshot expired",
  );
  await page
    .getByRole("button", { name: "Retry", exact: true })
    .first()
    .click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(
    page.getByLabel("Median elapsed time", { exact: true }).locator("strong"),
  ).toHaveText("2h");
});

test.describe("UTC buckets", () => {
  test.use({ timezoneId: "America/Los_Angeles" });
  test("a completion at midnight belongs to the next UTC day", async ({
    page,
  }) => {
    await fixture(page);
    await page.goto("reports?from_date=2026-12-03&until_date=2026-12-04");
    await expect(
      page.getByLabel("Median elapsed time", { exact: true }).locator("strong"),
    ).toHaveText("3h");
    const bucket = page.getByRole("link", {
      name: /1 Done on 2026-12-03$/,
    });
    await expect(bucket.locator("time")).toHaveText("Dec 3");
    await bucket.click();
    await expect(page.locator("[data-task-id]")).toHaveAttribute(
      "data-task-id",
      uuid(168),
    );
  });
});

for (const theme of [
  "material-light",
  "material-dark",
  "monokai-light",
  "monokai-dark",
  "solarized-light",
  "solarized-dark",
]) {
  test(`${theme}: report charts and tables remain accessible at both widths`, async ({
    page,
  }, info) => {
    await fixture(page);
    await page.addInitScript(
      (value) => localStorage.setItem("wingman-formation-theme", value),
      theme,
    );
    await page.goto("reports");
    await expect(
      page.getByLabel("Median elapsed time", { exact: true }).locator("strong"),
    ).toHaveText("2h");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-reports.png`),
      animations: "disabled",
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect(
      page.getByRole("table", { name: "Daily completions table · UTC" }),
    ).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await page.screenshot({
      path: info.outputPath(`${theme}-reports-narrow.png`),
      fullPage: true,
    });
  });
}
