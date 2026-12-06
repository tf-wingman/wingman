import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { endpoint, fixture, themes, initialTheme } from "./fixture";

type Metric = {
  code: string;
  value: number | null;
  unit: string;
  state: string;
  reporting_count: number | null;
  eligible_count: number | null;
  drill_down: { route: string; query: object } | null;
};
function tokens(
  code: string,
  value: number | null,
  reporting: number,
  eligible: number,
): Metric {
  return {
    code,
    value,
    unit: "tokens",
    state:
      eligible === reporting ? "measured" : reporting ? "partial" : "missing",
    reporting_count: reporting,
    eligible_count: eligible,
    drill_down: null,
  };
}
const daily = Array.from({ length: 7 }, (_, index) => ({
  date: `2026-12-0${index + 1}`,
  metrics:
    index === 0
      ? [
          tokens("input_tokens", 1_200_000, 1, 2),
          tokens("output_tokens", 600_000, 1, 2),
          tokens("total_tokens", 1_800_000, 1, 2),
        ]
      : index === 1
        ? [
            tokens("input_tokens", null, 0, 1),
            tokens("output_tokens", null, 0, 1),
            tokens("total_tokens", null, 0, 1),
          ]
        : [
            tokens("input_tokens", 0, 0, 0),
            tokens("output_tokens", 0, 0, 0),
            tokens("total_tokens", 0, 0, 0),
          ],
}));

for (const theme of themes) {
  test(`${theme} Hangar Commander uses reported input plus output, preserves missing coverage and only links real drill-downs`, async ({
    page,
  }, info) => {
    await fixture(page);
    await initialTheme(page, theme);
    await page.route(`${endpoint}/commander`, (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        headers: { "Access-Control-Allow-Origin": "*" },
        body: JSON.stringify({
          deployment: { id: "fleet", label: "Test fleet" },
          as_of: "2026-12-07T08:00:00Z",
          metrics: [
            {
              code: "agent_count",
              value: 32,
              unit: "agents",
              state: "measured",
              reporting_count: null,
              eligible_count: null,
              drill_down: { route: "/instances", query: {} },
            },
            {
              code: "reachable_node_count",
              value: 2,
              unit: "nodes",
              state: "measured",
              reporting_count: null,
              eligible_count: null,
              drill_down: { route: "/nodes", query: {} },
            },
            tokens("input_tokens_7d", 1_200_000, 1, 3),
            tokens("output_tokens_7d", 600_000, 1, 3),
            tokens("total_tokens_7d", 1_800_000, 1, 3),
          ],
          daily,
        }),
      }),
    );
    await page.goto("commander");
    await expect(page.locator(".primary-instrument")).toContainText(
      "Reported tokens · 7 days",
    );
    await expect(page.locator(".primary-instrument")).toContainText(
      "1,800,000",
    );
    await expect(page.locator(".primary-instrument")).toContainText(
      "partial · 1/3 turns reporting",
    );
    await expect(
      page.getByRole("link", { name: /Reported tokens/ }),
    ).toHaveCount(0);
    await expect(
      page.getByRole("group", {
        name: "2026-12-01, 1800000 Reported tokens",
        exact: true,
      }),
    ).toBeVisible();
    await expect(
      page.getByRole("group", {
        name: "2026-12-02, unknown Reported tokens",
        exact: true,
      }),
    ).toContainText("—");
    await expect(
      page.getByRole("group", {
        name: "2026-12-03, 0 Reported tokens",
        exact: true,
      }),
    ).toContainText("0");
    const first = page.getByRole("row").filter({ hasText: "2026-12-01" });
    await expect(first).toContainText("1,200,000");
    await expect(first).toContainText("600,000");
    await expect(first).toContainText("1,800,000");
    await expect(
      page.getByRole("row").filter({ hasText: "2026-12-02" }),
    ).toContainText("missing · 0/1 turns reporting");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath("commander-wide.png"),
      fullPage: true,
    });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    const dailyRegion = page.getByRole("region", {
      name: "Daily activity data",
      exact: true,
    });
    await dailyRegion.focus();
    await page.keyboard.press("ArrowRight");
    await expect
      .poll(() => dailyRegion.evaluate((element) => element.scrollLeft))
      .toBeGreaterThan(0);
    await page.screenshot({
      path: info.outputPath("commander-narrow.png"),
      fullPage: true,
    });
    await page.getByRole("link", { name: /Registered agents/ }).click();
    await expect(
      page.getByRole("heading", { name: "Instances", exact: true }),
    ).toBeVisible();
  });
}
