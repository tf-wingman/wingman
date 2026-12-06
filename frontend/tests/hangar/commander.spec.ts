import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { commander } from "./commander-fixture";
import { endpoint, fixture, themes, initialTheme } from "./fixture";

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
        body: JSON.stringify(commander),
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
