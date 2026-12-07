import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { endpoint, fixture, offlineId } from "./fixture";

test("node and instance inspection preserve offline records, filters and deep links without mutations", async ({
  page,
}) => {
  const methods = await fixture(page);
  await page.goto("nodes");
  await expect(page.locator("tbody tr")).toHaveCount(50);
  await expect(
    page
      .getByRole("row")
      .filter({
        has: page.getByRole("link", { name: "owner@secondary-3", exact: true }),
      }),
  ).toContainText("Stale");
  await page
    .getByRole("link", { name: "owner@endurance", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "owner@endurance", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByLabel("Node details").getByText("Offline", { exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "View instances on this node" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(2);
  await expect(
    page.getByRole("combobox", { name: "Node", exact: true }),
  ).toHaveValue(offlineId);
  await page
    .getByRole("combobox", { name: "Status", exact: true })
    .selectOption("ended");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await page.getByRole("link", { name: "Ended reviewer", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Ended reviewer", exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel("Instance details")).toContainText(
    "native-ended-thread",
  );
  await expect(page.getByLabel("Instance details")).toContainText("Revision 3");
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Ended reviewer", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Back to instances" }).click();
  await expect(
    page.getByRole("combobox", { name: "Node", exact: true }),
  ).toHaveValue(offlineId);
  await expect(
    page.getByRole("combobox", { name: "Status", exact: true }),
  ).toHaveValue("ended");
  expect(methods.every((method) => method === "GET")).toBeTruthy();
});

test("instance filters can select the 101st node, group and template together", async ({
  page,
}) => {
  await fixture(page);
  const selectors = [
    ["Node", "nodes", "node_id"],
    ["Group", "groups", "group_id"],
    ["Template", "templates", "template_id"],
  ] as const;
  for (const [, collection] of selectors) {
    const choices = Array.from({ length: 101 }, (_, i) => ({
      id: `${collection}-${i + 1}`,
      name: `Choice ${i + 1}`,
      ssh: { user: "owner", host: `node-${i + 1}` },
    }));
    await page.route(`${endpoint}/${collection}?**`, (route) => {
      const next =
        new URL(route.request().url()).searchParams.get("cursor") ===
        "page-two";
      return route.fulfill({
        json: {
          items: next ? choices.slice(100) : choices.slice(0, 100),
          next_cursor: next ? null : "page-two",
        },
      });
    });
  }
  await page.goto("instances");
  for (const [label, collection] of selectors) {
    const more = page.getByRole("button", {
      name: `More ${collection}`,
      exact: true,
    });
    await more.click();
    await page
      .getByRole("combobox", { name: label, exact: true })
      .selectOption(`${collection}-101`);
    await expect(more).toHaveCount(0);
  }
  const request = page.waitForRequest(
    (req) =>
      req.url().startsWith(endpoint + "/instances?") &&
      req.url().includes("node_id="),
  );
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  const query = new URL((await request).url()).searchParams;
  for (const [, collection, key] of selectors)
    expect(query.get(key)).toBe(`${collection}-101`);
});

test("node paging is bounded and browser history restores the previous page", async ({
  page,
}) => {
  await fixture(page);
  await page.goto("nodes");
  await expect(page.locator("tbody tr")).toHaveCount(50);
  await page.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(page.locator("tbody tr")).toHaveCount(10);
  await page
    .getByRole("button", { name: "Previous page", exact: true })
    .click();
  await expect(page.locator("tbody tr")).toHaveCount(50);
  await expect(
    page.getByRole("link", { name: "owner@atlantis", exact: true }),
  ).toBeVisible();
});

test("failed refresh retains the last successful directory and permits retry", async ({
  page,
}) => {
  await fixture(page);
  await page.goto("nodes");
  await expect(page.locator("tbody tr")).toHaveCount(50);
  await page.route(`${endpoint}/nodes?**`, (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      headers: { "Access-Control-Allow-Origin": "*" },
      body: JSON.stringify({
        code: "database_unavailable",
        message: "Directory temporarily unavailable",
        retryable: true,
      }),
    }),
  );
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Directory temporarily unavailable",
  );
  await expect(page.locator("tbody tr")).toHaveCount(50);
  await page.unroute(`${endpoint}/nodes?**`);
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.locator("tbody tr")).toHaveCount(50);
});

test("an expired directory cursor restarts at a fresh first page", async ({
  page,
}) => {
  await fixture(page);
  await page.route(`${endpoint}/nodes?**`, async (route) => {
    if (!new URL(route.request().url()).searchParams.get("cursor"))
      return route.fallback();
    await route.fulfill({
      status: 410,
      contentType: "application/json",
      headers: { "Access-Control-Allow-Origin": "*" },
      body: JSON.stringify({
        code: "cursor_expired",
        message: "Refresh to start a new snapshot",
        retryable: false,
      }),
    });
  });
  await page.goto("nodes?cursor=expired");
  await expect(page.getByRole("alert")).toContainText(
    "Refresh to start a new snapshot",
  );
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.locator("tbody tr")).toHaveCount(50);
  expect(new URL(page.url()).searchParams.has("cursor")).toBeFalsy();
});

for (const theme of [
  "material-light",
  "material-dark",
  "monokai-light",
  "monokai-dark",
  "solarized-light",
  "solarized-dark",
]) {
  test(`${theme} gives accessible node and instance views at wide and narrow widths`, async ({
    page,
  }, info) => {
    await fixture(page);
    await page.goto("config");
    await page
      .getByRole("combobox", { name: "Theme", exact: true })
      .selectOption(theme);
    await page.goto("nodes");
    await expect(page.locator("tbody tr")).toHaveCount(50);
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-nodes.png`),
      animations: "disabled",
    });
    await page
      .getByRole("link", { name: "owner@endurance", exact: true })
      .click();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect(page.getByLabel("Node details")).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-node-narrow.png`),
      fullPage: true,
    });
    await page
      .getByRole("link", { name: "View instances on this node" })
      .click();
    await expect(page.locator("tbody tr")).toHaveCount(2);
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  });
}
