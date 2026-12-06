import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { operatorFixture } from "./operator-fixture";
import { uuid } from "./fixture";

test("Commander and Reports agree at one unfiltered snapshot and daily links open exact Task IDs", async ({
  page,
}) => {
  const state = await operatorFixture(page);
  await page.goto("commander");
  await expect(page.locator(".primary-instrument .metric-value")).toHaveText(
    "2",
  );
  const reports = page.getByRole("link").filter({ hasText: "Working tasks" });
  await expect(reports.locator(".metric-value")).toHaveText("3");
  await reports.click();
  await expect(
    page.getByLabel("Done cohort", { exact: true }).locator("strong"),
  ).toHaveText("2");
  expect(state.snapshots.size).toBe(1);
  await page.goBack();
  await page.locator(".primary-instrument").click();
  await expect(page.locator("[data-task-id]")).toHaveCount(2);
  await expect(page.locator(`[data-task-id="${uuid(108)}"]`)).toHaveCount(1);
  await expect(page.locator(`[data-task-id="${uuid(168)}"]`)).toHaveCount(1);
  expect(new Set(state.methods)).toEqual(new Set(["GET"]));
});

for (const theme of [
  "material-light",
  "material-dark",
  "monokai-light",
  "monokai-dark",
  "solarized-light",
  "solarized-dark",
]) {
  test(`${theme}: Formation Config review and Commander are accessible`, async ({
    page,
  }, info) => {
    await operatorFixture(page);
    await page.addInitScript(
      (value) => localStorage.setItem("wingman-formation-theme", value),
      theme,
    );
    await page.goto("config");
    await page.getByLabel("Dispatch concurrency (turns)").fill("12");
    await page
      .getByRole("button", { name: "Review changes", exact: true })
      .click();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-formation-config.png`),
      animations: "disabled",
    });
    await page.getByRole("button", { name: "Back", exact: true }).click();
    await page.getByRole("button", { name: "Discard", exact: true }).click();
    await page.getByRole("link", { name: "Commander", exact: true }).click();
    await expect(page.locator(".primary-instrument .metric-value")).toHaveText(
      "2",
    );
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath(`${theme}-formation-commander-narrow.png`),
      fullPage: true,
    });
  });
}
