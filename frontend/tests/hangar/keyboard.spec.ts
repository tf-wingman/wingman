import { test, expect, type Page, type Locator } from "@playwright/test";
import { endpoint, fixture } from "./fixture";

async function tabTo(page: Page, target: Locator, backwards = false) {
  for (let count = 0; count < 60; count++) {
    if (await target.evaluate((element) => element === document.activeElement))
      return;
    await page.keyboard.press(backwards ? "Shift+Tab" : "Tab");
  }
  throw new Error("The target could not be reached with the keyboard");
}

test("keyboard-only membership probe, modal dismissal and ended-instance inspection work at narrow width", async ({
  page,
}) => {
  await fixture(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route(`${endpoint}/node-probes`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      headers: { "Access-Control-Allow-Origin": "*" },
      body: JSON.stringify({
        state: "confirmation_required",
        fingerprint: "SHA256:keyboard-confirmation",
      }),
    }),
  );
  await page.goto("nodes");
  await expect(page.locator("tbody tr")).toHaveCount(50);
  const add = page.getByRole("button", { name: "Add node", exact: true });
  await tabTo(page, add);
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("textbox", { name: "SSH username", exact: true }),
  ).toBeFocused();
  await page.keyboard.type("owner");
  await page.keyboard.press("Tab");
  await page.keyboard.type("buran");
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("spinbutton", { name: "SSH port", exact: true }),
  ).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.type("fleet-admin");
  await page.keyboard.press("Tab");
  await page.keyboard.type("https://buran.test/api/v1");
  await tabTo(
    page,
    page.getByRole("button", { name: "Verify installation", exact: true }),
  );
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("SSH verification")).toContainText(
    "SHA256:keyboard-confirmation",
  );
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(add).toBeFocused();
  await tabTo(
    page,
    page.getByRole("link", { name: "Instances", exact: true }),
    true,
  );
  await page.keyboard.press("Enter");
  await expect(page.locator("tbody tr")).toHaveCount(2);
  await tabTo(
    page,
    page.getByRole("link", { name: "Ended reviewer", exact: true }),
  );
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Instance details")).toContainText(
    "native-ended-thread",
  );
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
});
