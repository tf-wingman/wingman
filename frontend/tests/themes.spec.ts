import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const themes = [
  "material-light",
  "material-dark",
  "monokai-light",
  "monokai-dark",
  "solarized-light",
  "solarized-dark",
];

test.beforeEach(async ({ context }) => {
  await context.addInitScript(() => {
    localStorage.setItem(
      "wingman-file_store-endpoint",
      "https://127.0.0.1:58412/files-api/api/v1",
    );
  });
});

for (const theme of themes) {
  test(`${theme} covers catalog, Config, detail and narrow keyboard navigation`, async ({
    page,
  }, info) => {
    await page.goto("config");
    await page
      .getByRole("combobox", { name: "Theme", exact: true })
      .selectOption(theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await page.screenshot({
      animations: "disabled",
      path: info.outputPath(`${theme}-config.png`),
      fullPage: true,
    });
    const configAudit = await new AxeBuilder({ page }).analyze();
    expect(configAudit.violations).toEqual([]);
    const previewCap = page.getByLabel("Preview limit (bytes)");
    await previewCap.fill(String(Number(await previewCap.inputValue()) + 1));
    await page.getByRole("button", { name: "Review changes" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.screenshot({
      animations: "disabled",
      path: info.outputPath(`${theme}-dialog.png`),
    });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.keyboard.press("Escape");
    await page.goto("files");
    await expect(page.locator("tbody tr")).toHaveCount(50);
    await page.screenshot({
      animations: "disabled",
      path: info.outputPath(`${theme}-catalog.png`),
      fullPage: false,
    });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.getByLabel("Filename", { exact: true }).fill("ledger.csv");
    await page.getByRole("button", { name: "Filter", exact: true }).click();
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await page.getByRole("link", { name: "ledger.csv", exact: true }).click();
    await expect(page.locator(".preview pre")).toContainText("cash,100");
    await page.screenshot({
      animations: "disabled",
      path: info.outputPath(`${theme}-detail.png`),
      fullPage: true,
    });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect(page.locator(".inspector")).toHaveCSS(
      "animation-name",
      "none",
    );
    await expect(page.locator(".catalog-panel")).not.toBeVisible();
    await page.getByRole("link", { name: "Back to files" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Filename", { exact: true })).toHaveValue(
      "ledger.csv",
    );
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
    await page.screenshot({
      animations: "disabled",
      path: info.outputPath(`${theme}-narrow.png`),
      fullPage: true,
    });
  });
}
