import { expect, test, type Locator, type Page } from "@playwright/test";
import { uuid } from "./fixture";
import { operatorFixture } from "./operator-fixture";

async function tabTo(page: Page, target: Locator) {
  for (let count = 0; count < 120; count++) {
    if (await target.evaluate((element) => element === document.activeElement))
      return;
    await page.keyboard.press("Tab");
  }
  throw new Error("The control was not reachable through the Tab order");
}

for (const width of [1440, 390]) {
  test(`${width}px: keyboard-only Project, board, Task revision, Report and Config dialog journey`, async ({
    page,
  }) => {
    const state = await operatorFixture(page);
    await page.setViewportSize({ width, height: 1000 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("board");
    await tabTo(
      page,
      page.getByRole("link", { name: "Projects", exact: true }),
    );
    await page.keyboard.press("Enter");
    await tabTo(page, page.getByLabel("Search projects"));
    await page.keyboard.type("Ledger");
    await page.keyboard.press("Enter");
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await tabTo(
      page,
      page.getByRole("link", { name: "Ledger audit", exact: true }),
    );
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Project details")).toContainText(
      "/workspace/ledger",
    );
    await tabTo(
      page,
      page.getByRole("link", { name: "Open project board", exact: true }),
    );
    await page.keyboard.press("Enter");
    if (width < 600) {
      await tabTo(page, page.getByLabel("Lane", { exact: true }));
      await page.keyboard.press("End");
      await page.keyboard.press("Enter");
      await expect(page.getByLabel("Closed lane")).toBeVisible();
    }
    await tabTo(page, page.locator(`[data-task-id="${uuid(108)}"]`));
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Original payload")).toBeVisible();
    await tabTo(page, page.getByLabel("Revision (entry sequence)"));
    await page.keyboard.press("ControlOrMeta+A");
    await page.keyboard.type("4");
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Task revision")).toContainText("Revision 4");
    await expect(page.locator(".history-entries > li")).toHaveCount(4);
    await tabTo(page, page.getByRole("link", { name: "Reports", exact: true }));
    await page.keyboard.press("Enter");
    const bar = page.getByRole("link", { name: /1 Done on 2026-12-02$/ });
    await tabTo(page, bar);
    await page.keyboard.press("Enter");
    await expect(page.locator("[data-task-id]")).toHaveCount(1);
    await tabTo(page, page.getByRole("link", { name: "Config", exact: true }));
    await page.keyboard.press("Enter");
    await tabTo(page, page.getByLabel("Dispatch concurrency (turns)"));
    await page.keyboard.press("ControlOrMeta+A");
    await page.keyboard.type("12");
    const review = page.getByRole("button", {
      name: "Review changes",
      exact: true,
    });
    await tabTo(page, review);
    await page.keyboard.press("Enter");
    const back = page.getByRole("button", { name: "Back", exact: true });
    await expect(back).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await expect(
      page.getByRole("button", { name: "Apply", exact: true }),
    ).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(back).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(review).toBeFocused();
    expect(state.writes).toHaveLength(0);
    expect(new Set(state.methods)).toEqual(new Set(["GET"]));
  });
}
