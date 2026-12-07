import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { uuid } from "./fixture";
import { operatorFixture } from "./operator-fixture";

for (const theme of [
  "material-light",
  "material-dark",
  "monokai-light",
  "monokai-dark",
  "solarized-light",
  "solarized-dark",
]) {
  test(`${theme}: board, Config form, project inspector and narrow Task remain accessible`, async ({
    page,
  }, info) => {
    await operatorFixture(page);
    await page.addInitScript(
      (value) => localStorage.setItem("wingman-formation-theme", value),
      theme,
    );
    await page.goto("board");
    await expect(
      page.getByLabel("Queue lane").getByLabel("56 tasks", { exact: true }),
    ).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-board.png`),
      animations: "disabled",
    });
    await page.goto("config");
    const concurrency = page.getByLabel("Dispatch concurrency (turns)");
    const original = await concurrency.inputValue();
    await concurrency.fill(original === "12" ? "14" : "12");
    const review = page.getByRole("button", {
      name: "Review changes",
      exact: true,
    });
    await review.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("dialog")).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-config-form.png`),
      animations: "disabled",
    });
    await page.keyboard.press("Escape");
    await expect(review).toBeFocused();
    await concurrency.fill(original);
    await page.goto(`projects/${uuid(1)}`);
    await expect(page.getByLabel("Project details")).toContainText(
      "Audit artifacts",
    );
    await page.getByLabel("Project details").evaluate(async (element) => {
      await Promise.all(
        element
          .getAnimations({ subtree: true })
          .map((animation) => animation.finished),
      );
    });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-project.png`),
      animations: "disabled",
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(`tasks/${uuid(112)}`);
    await expect(page.getByLabel("Immutable assignments")).toContainText(
      "Unknown node",
    );
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-task-narrow.png`),
      fullPage: true,
    });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
  });
}
