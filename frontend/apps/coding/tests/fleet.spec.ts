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
      const instances =
        url.searchParams.get("lifecycle") === "ended" ? [previous] : [worker];
      return route.fulfill({
        json: { items: instances, next_cursor: null, snapshot: "fleet" },
      });
    }
    if (path === `instances/${worker.id}`)
      return route.fulfill({ json: worker });
    if (path === `instances/${previous.id}`)
      return route.fulfill({ json: previous });
    if (path.endsWith("/events")) return route.fulfill({ status: 503 });
    if (path.endsWith("/coding"))
      return route.fulfill({
        json: { actions: [], turn: null, task_id: null },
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
    throw new Error(`Unexpected request ${url}`);
  });
});

test("pages stored conversation of an offline agent and deep-links under the configured base", async ({
  page,
}) => {
  await page.goto("./");
  await page.getByRole("link", { name: /Release agent.*Offline/ }).click();
  await expect(page.getByText("Release build succeeded.")).toBeVisible();
  await expect(page.locator("pre code")).toHaveText("make release\n");
  await expect(page.getByText("Prepared task instructions")).toBeHidden();
  await page
    .locator("summary")
    .filter({ hasText: /^Activity/ })
    .click();
  await expect(page.getByText("Prepared task instructions")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/coding/${worker.id}$`));
  await page.getByRole("button", { name: "Older" }).click();
  await expect(page.getByText("Build requested.")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Build requested.")).toBeVisible();
  await page.getByRole("button", { name: "Latest" }).click();
  await expect(page.getByText("Release build succeeded.")).toBeVisible();
  await page.getByRole("link", { name: "Ended" }).click();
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
  await page.getByRole("link", { name: /Release agent.*Offline/ }).click();
  await expect(page.getByRole("complementary", { name: "Fleet" })).toBeHidden();
  await expect(page.getByText("Release build succeeded.")).toBeVisible();
  await page.getByText("Preferences", { exact: true }).click();
  for (const [theme] of themes) {
    await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  }
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute(
    "data-theme",
    "solarized-dark",
  );
  await page.getByRole("link", { name: "Back to instances" }).click();
  await expect(page.getByRole("link", { name: /Release agent/ })).toBeVisible();
});
