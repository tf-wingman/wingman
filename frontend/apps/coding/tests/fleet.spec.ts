import { expect, test } from "@playwright/test";
import { themes } from "@wingman/ui";

const worker = {
  id: "86631a1a-9fb3-48c1-83ed-b8366245b951",
  label: "Release agent",
  node: { id: "node", label: "buran" },
  group: { id: "drone", label: "Drone" },
  base_group: "drone",
  workspace: "/srv/work/release",
  project_id: null,
  connector: "codex",
  model: "gpt-5",
  status: "idle",
  reachability: "offline",
  conversation_id: "dd997599-54bb-45c2-abd5-2c9f5cffb105",
  ended_at: null,
};
const previous = {
  ...worker,
  id: "a5ddcc15-9e22-41ab-bfac-6574870724ed",
  label: "Earlier release",
  status: "ended",
  ended_at: "2025-01-01T00:00:00Z",
};
const second = {
  ...worker,
  id: "58ca094a-39af-45db-8200-00e844ad2c22",
  node: { id: "endeavour", label: "endeavour" },
  workspace: "/srv/work/alternative",
  conversation_id: "29626655-1e2d-4f79-b8d9-02fea4209e80",
  base_group: "direct",
  reachability: "reachable",
  waiting_for_decision: true,
};

test.beforeEach(async ({ page }) => {
  await page.route("**/coding/config.js", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: 'window.WINGMAN_CONFIG = {apiBase: "https://hangar.example/api/v1"};',
    }),
  );
  await page.route("https://hangar.example/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const prefix = "/api/v1/";
    const path = url.pathname.slice(prefix.length);
    if (path === "meta")
      return route.fulfill({
        json: {
          service: "hangar",
          api_major: 1,
          deployment: { id: "fixture", label: "Fixture cluster" },
          node: null,
          public_web_bases: { hangar: null, formation: null, file_store: null },
        },
      });
    if (path === "instances") {
      const ended = url.searchParams.get("lifecycle") === "ended";
      const next = url.searchParams.get("cursor") === "next";
      const instances = ended ? [previous] : next ? [second] : [worker];
      return route.fulfill({
        json: {
          items: instances,
          next_cursor: ended || next ? null : "next",
          snapshot: "fleet",
        },
      });
    }
    if (path === `instances/${worker.id}`)
      return route.fulfill({ json: worker });
    if (path === `instances/${previous.id}`)
      return route.fulfill({ json: previous });
    if (path === `instances/${second.id}`)
      return route.fulfill({ json: second });
    if (path.endsWith("/events")) return route.fulfill({ status: 503 });
    if (path.endsWith("/coding"))
      return route.fulfill({
        json: {
          actions: path.includes(second.id) ? ["send"] : [],
          turn: null,
          task_id: null,
        },
      });
    if (path === `conversations/${worker.conversation_id}/entries`) {
      const older = url.searchParams.get("cursor") === "older";
      return route.fulfill({
        json: {
          items: [
            ...(!older
              ? [
                  {
                    id: "activity",
                    sequence: 50,
                    kind: "input",
                    at: "2025-01-01T12:00:00Z",
                    actor: { kind: "system", id: null },
                    actor_label: null,
                    text: "Prepared task instructions",
                    attachments: [],
                    task_ref: null,
                    delivery_state: null,
                  },
                ]
              : []),
            {
              id: older ? "older" : "newer",
              sequence: older ? 1 : 51,
              kind: "output",
              at: "2025-01-01T12:00:00Z",
              actor: { kind: "agent", id: worker.id },
              actor_label: worker.label,
              text: older
                ? "Build requested."
                : "Release build succeeded.\n\n```sh\nmake release\n```",
              attachments: [],
              task_ref: null,
              delivery_state: null,
            },
          ],
          previous_cursor: older ? null : "older",
          next_cursor: older ? "newer" : null,
        },
      });
    }
    if (path === `conversations/${second.conversation_id}/entries`)
      return route.fulfill({
        json: { items: [], previous_cursor: null, next_cursor: null },
      });
    throw new Error(`Unexpected request ${url}`);
  });
});

test("pages stored conversation of an offline agent and deep-links under the configured base", async ({
  page,
}) => {
  await page.goto("./");
  await expect(page.getByText("Release build succeeded.")).toBeVisible();
  await expect(page.locator("pre code")).toHaveText("make release\n");
  await expect(page.getByText("Prepared task instructions")).toBeHidden();
  await page
    .locator("summary")
    .filter({ hasText: /^Conversation details/ })
    .click();
  await expect(page.getByText("Prepared task instructions")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/coding/${worker.id}$`));
  await page.getByRole("button", { name: "Older" }).click();
  await expect(page.getByText("Build requested.")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Build requested.")).toBeVisible();
  await page.getByRole("button", { name: "Latest" }).click();
  await expect(page.getByText("Release build succeeded.")).toBeVisible();
  await page.getByRole("button", { name: "Inbox menu" }).click();
  await page.getByRole("button", { name: "Ended threads" }).click();
  await expect(
    page.getByRole("link", { name: /Earlier release/ }),
  ).toBeVisible();
});

test("opens a narrow instance view and persists each theme", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 820 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto("./");
  await expect(page.locator("html")).toHaveAttribute(
    "data-theme",
    "material-dark",
  );
  await expect(page.getByRole("complementary", { name: "Fleet" })).toBeHidden();
  await expect(page.getByText("Release build succeeded.")).toBeVisible();
  await page.getByRole("button", { name: "Thread menu" }).click();
  await page.getByRole("button", { name: "Preferences", exact: true }).click();
  for (const [theme] of themes) {
    await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  }
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute(
    "data-theme",
    "solarized-dark",
  );
  await page.getByRole("button", { name: "Threads", exact: true }).click();
  await expect(page.getByRole("link", { name: /Release agent/ })).toBeVisible();
});

test("searches successive pages and keeps only one row for a draft", async ({
  page,
}) => {
  await page.goto("./");
  await expect(page).toHaveURL(new RegExp(`/coding/${worker.id}$`));
  await page.getByRole("button", { name: "Find thread", exact: true }).click();
  const filter = page.getByRole("searchbox");
  await filter.fill("endeavour");
  await expect(page.getByText("No matches on loaded pages")).toBeVisible();
  await page.getByRole("button", { name: "Search next page" }).click();
  await page
    .getByRole("link", { name: /Release agent.*endeavour.*Decision needed/ })
    .click();
  const message = page.getByRole("textbox", { name: "Message" });
  await expect(message).toBeFocused();
  await message.fill("Plan the alternative release.");
  const drafts = page.getByRole("region", { name: "Drafts" });
  await expect(
    drafts.getByRole("link", { name: /Release agent.*endeavour/ }),
  ).toHaveCount(1);
  await expect(
    page.getByRole("region", { name: "Open threads" }).getByRole("link"),
  ).toHaveCount(0);
  await filter.fill("no matching workspace");
  await expect(
    page.getByText("No matching threads", { exact: true }),
  ).toBeVisible();
  await filter.fill("");
  await page.getByRole("link", { name: /Release agent.*Offline/ }).click();
  await drafts.getByRole("link", { name: /Release agent.*endeavour/ }).click();
  await expect(message).toHaveValue("Plan the alternative release.");
  await page.goto("./");
  await expect(page).toHaveURL(new RegExp(`/coding/${second.id}$`));
  await expect(message).toHaveValue("Plan the alternative release.");
  await page.goto(`./${worker.id}`);
  await expect(page).toHaveURL(new RegExp(`/coding/${worker.id}$`));
});

test("keeps the collapsed Inbox out of keyboard navigation and anchors menus", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("./");
  await expect(page.getByRole("heading", { name: worker.label })).toBeVisible();
  const trigger = page.getByRole("button", { name: "Thread menu" });
  await trigger.click();
  const menu = page.locator(".coding-menu:popover-open");
  await expect(
    page.getByRole("button", { name: "Thread details" }),
  ).toBeFocused();
  const buttonRect = (await trigger.boundingBox())!;
  const menuRect = (await menu.boundingBox())!;
  expect(Math.abs(buttonRect.x - menuRect.x)).toBeLessThan(1);
  expect(
    Math.abs(buttonRect.y + buttonRect.height + 4 - menuRect.y),
  ).toBeLessThan(1);
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await page.getByRole("button", { name: "Collapse Inbox" }).click();
  await expect(
    page.getByRole("navigation", { name: "Inbox actions" }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Threads", exact: true }),
  ).toBeFocused();
  await page.getByRole("button", { name: "Threads", exact: true }).click();
  await expect(
    page.getByRole("navigation", { name: "Inbox actions" }),
  ).toBeVisible();
});

test("offers one creation action in an empty Inbox", async ({ page }) => {
  await page.route("https://hangar.example/api/v1/instances?**", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }),
  );
  await page.goto("./");
  await expect(
    page.getByText("No open threads", { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "New thread" })).toHaveCount(1);
  await expect(page.locator(".coding-instance-name")).toHaveCount(0);
});
