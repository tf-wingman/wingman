import { test, expect, type Page, type Route } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import {
  endpoint,
  fixture,
  instances,
  offlineId,
  themes,
  initialTheme,
} from "./fixture";
import type {
  Conversation,
  Entry,
  EntryWindow,
} from "../../apps/hangar/src/conversation-model";

const conversationId = instances[1].conversation_id!;
const taskId = "019b2a9e-c600-7000-8000-000000000601";
const taskEntryId = "019b2a9e-c600-7000-8000-000000000602";
const conversationEntryId = "019b2a9e-c600-7000-8000-000000000603";
const text =
  "Repeated stored message.\n  spacing preserved <script>alert(1)</script>";
const at = "2026-12-06T08:00:00Z";
function respond(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: "application/json",
    headers: { "Access-Control-Allow-Origin": "*" },
    body: JSON.stringify(body),
  });
}

async function conversationsFixture(page: Page) {
  await fixture(page);
  const state = { latest: 120, expired: false, requests: [] as URL[] };
  await page.route(`${endpoint}/meta`, (route) =>
    respond(route, {
      service: "hangar",
      api_major: 1,
      deployment: { id: "fleet", label: "Test fleet" },
      node: { id: offlineId, label: "owner@endurance" },
      public_web_bases: {
        hangar: null,
        formation: "https://formation.test/board",
        file_store: "https://files.test/store",
      },
    }),
  );
  await page.route(`${endpoint}/conversations?**`, (route) => {
    const url = new URL(route.request().url());
    state.requests.push(url);
    const record: Conversation = {
      id: conversationId,
      agent: { id: instances[1].id, label: "Ended reviewer" },
      node: { id: offlineId, label: "owner@endurance" },
      latest_at: at,
      latest_sequence: state.latest,
      matching_anchors: url.searchParams.get("q")
        ? [60, 61].map((sequence) => ({
            entry_id: `entry-${sequence}`,
            sequence,
          }))
        : [],
    };
    return respond(route, {
      items: [record],
      next_cursor: null,
      snapshot: "snapshot",
      as_of: at,
    });
  });
  await page.route(
    `${endpoint}/conversations/${conversationId}/entries?**`,
    (route) => {
      const url = new URL(route.request().url());
      state.requests.push(url);
      if (state.expired && url.searchParams.has("cursor")) {
        state.expired = false;
        return respond(
          route,
          {
            code: "cursor_expired",
            message: "Transcript snapshot expired",
            fields: [],
            blockers: [],
          },
          410,
        );
      }
      const limit = Number(url.searchParams.get("limit"));
      const cursor = url.searchParams.get("cursor");
      const [direction, anchor, frozen] = cursor?.split("-") || [];
      const maximum = frozen ? Number(frozen) : state.latest;
      let start = Math.max(1, maximum - limit + 1);
      if (
        url.searchParams.has("around") ||
        url.searchParams.has("around_entry_id")
      )
        start = Math.min(
          Math.max(
            1,
            (url.searchParams.has("around_entry_id")
              ? 60
              : Number(url.searchParams.get("around"))) - Math.floor(limit / 2),
          ),
          Math.max(1, maximum - limit + 1),
        );
      if (direction === "before") start = Math.max(1, Number(anchor) - limit);
      if (direction === "after") start = Number(anchor) + 1;
      const end =
        direction === "before"
          ? Number(anchor) - 1
          : Math.min(maximum, start + limit - 1);
      const items: Entry[] = Array.from(
        { length: Math.max(0, end - start + 1) },
        (_, index) => {
          const sequence = start + index;
          return {
            id: sequence === 60 ? conversationEntryId : `entry-${sequence}`,
            sequence,
            kind: sequence === 60 ? "question" : "result",
            at,
            actor: { kind: "agent", id: instances[1].id },
            actor_label: "Ended reviewer",
            text,
            attachments:
              sequence === 60
                ? [{ hash: "a".repeat(64), filename: "Ledger <final>.pdf" }]
                : [],
            source_message_id: null,
            dispatch_id: null,
            task_ref:
              sequence === 60
                ? { task_id: taskId, entry_id: taskEntryId }
                : null,
            dm:
              sequence === 60
                ? {
                    platform: "discord",
                    direction: "inbound",
                    external_account_id: "review-bot",
                    dm_id: "private-channel",
                  }
                : sequence === 61
                  ? {
                      platform: "telegram",
                      direction: "inbound",
                      external_account_id: "review-bot",
                      dm_id: "-101",
                      is_dm: false,
                      topic_id: 8,
                    }
                  : null,
            delivery_state: "delivered",
          };
        },
      );
      const body: EntryWindow = {
        items,
        previous_cursor: start > 1 ? `before-${start}-${maximum}` : null,
        next_cursor: end < maximum ? `after-${end}-${maximum}` : null,
        as_of: at,
        snapshot: "snapshot",
      };
      return respond(route, body);
    },
  );
  return state;
}

for (const theme of themes) {
  test(`${theme} search uses server filters and restores the selected hit after reading exact repeated transcript entries`, async ({
    page,
  }, info) => {
    const state = await conversationsFixture(page);
    await initialTheme(page, theme);
    await page.goto("conversations");
    await page
      .getByRole("searchbox", { name: "Search stored entries" })
      .fill("Repeated");
    await page
      .getByRole("combobox", { name: "Agent", exact: true })
      .selectOption(instances[1].id);
    await page
      .getByRole("combobox", { name: "Node", exact: true })
      .selectOption(offlineId);
    await page
      .getByRole("combobox", { name: "Platform", exact: true })
      .selectOption("discord");
    await page
      .getByRole("combobox", { name: "Entry kind", exact: true })
      .selectOption("question");
    await page
      .getByRole("textbox", { name: "Task ID", exact: true })
      .fill(taskId);
    await page.getByLabel("From (UTC)").fill("2026-12-01T00:00");
    await page.getByLabel("Until (UTC)").fill("2026-12-07T00:00");
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await expect(
      page.getByRole("link", { name: "Entry 60", exact: true }),
    ).toBeVisible();
    expect(
      Object.fromEntries(
        state.requests
          .filter((url) => url.pathname.endsWith("/conversations"))
          .at(-1)!.searchParams,
      ),
    ).toMatchObject({
      q: "Repeated",
      agent_id: instances[1].id,
      node_id: offlineId,
      platform: "discord",
      kind: "question",
      task_id: taskId,
      from: "2026-12-01T00:00:00Z",
      until: "2026-12-07T00:00:00Z",
    });
    await page.getByRole("link", { name: "Entry 60", exact: true }).click();
    await expect(page.getByRole("article")).toHaveCount(50);
    await expect(
      page.getByRole("article", { name: "Entry 60", exact: true }),
    ).toContainText(text);
    await expect(
      page.getByRole("article", { name: "Entry 61", exact: true }),
    ).toContainText(text);
    await expect(page.locator(".transcript-entry script")).toHaveCount(0);
    await expect(
      page.getByRole("link", { name: `Task ${taskId}`, exact: true }),
    ).toHaveAttribute(
      "href",
      `https://formation.test/board/tasks/${taskId}?entry=${taskEntryId}`,
    );
    await expect(
      page.getByRole("link", { name: "Ledger <final>.pdf", exact: true }),
    ).toHaveAttribute(
      "href",
      `https://files.test/store/files/${"a".repeat(64)}?filename=Ledger%20%3Cfinal%3E.pdf`,
    );
    await expect(
      page.getByRole("article", { name: "Entry 60", exact: true }),
    ).toContainText(
      "Discord · inbound · Account review-bot · DM private-channel",
    );
    await expect(
      page.getByRole("article", { name: "Entry 61", exact: true }),
    ).toContainText(
      "Telegram · inbound · Account review-bot · Channel -101 · Topic 8",
    );
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({ path: info.outputPath("transcript-wide.png") });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator("#entry-60").scrollIntoViewIfNeeded();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({ path: info.outputPath("transcript-narrow.png") });
    await page.reload();
    await expect(page.locator("#entry-60")).toHaveClass(/is-anchor/);
    await page.getByRole("link", { name: "Back to results" }).click();
    await expect(
      page.getByRole("searchbox", { name: "Search stored entries" }),
    ).toHaveValue("Repeated");
    await expect(
      page.getByRole("link", { name: "Entry 60", exact: true }),
    ).toHaveAttribute("aria-current", "true");
  });
}

test("a cross-service entry UUID opens the exact transcript entry after reload", async ({
  page,
}) => {
  const state = await conversationsFixture(page);
  await page.goto(
    `conversations/${conversationId}?entry=${conversationEntryId}`,
  );
  await expect(page.locator("#entry-60")).toHaveClass(/is-anchor/);
  await expect(page.locator("#entry-60")).toBeInViewport();
  expect(
    state.requests.some(
      (url) => url.searchParams.get("around_entry_id") === conversationEntryId,
    ),
  ).toBe(true);
  await page.reload();
  await expect(page.locator("#entry-60")).toHaveClass(/is-anchor/);
});

test("an initially empty Conversation reports its first arriving entry without replacing the empty snapshot", async ({
  page,
}) => {
  await page.clock.install();
  const state = await conversationsFixture(page);
  state.latest = 0;
  await page.goto(`conversations/${conversationId}`);
  await expect(page.getByText("No entries in this window.")).toBeVisible();
  state.latest = 1;
  await page.clock.fastForward(11000);
  await expect(
    page.getByRole("button", { name: "New entries (1)", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("article")).toHaveCount(0);
  await page
    .getByRole("button", { name: "New entries (1)", exact: true })
    .click();
  await expect(
    page.getByRole("article", { name: "Entry 1", exact: true }),
  ).toBeVisible();
});

test("Clear discards an unsubmitted search draft even when the URL has no filters", async ({
  page,
}) => {
  await conversationsFixture(page);
  await page.goto("conversations");
  await page
    .getByRole("searchbox", { name: "Search stored entries" })
    .fill("Unsubmitted draft");
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await expect(
    page.getByRole("searchbox", { name: "Search stored entries" }),
  ).toHaveValue("");
});

test("snapshot pages go beyond a search hit and new entries preserve historical scroll until selected", async ({
  page,
}) => {
  await page.clock.install();
  const state = await conversationsFixture(page);
  await page.goto(`conversations/${conversationId}?q=Repeated&entry=60`);
  await expect(page.getByRole("article")).toHaveCount(50);
  await page
    .getByRole("button", { name: "Older entries", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("article", { name: "Entry 1", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("article")).toHaveCount(34);
  await page
    .getByRole("button", { name: "Newer entries", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("article", { name: "Entry 60", exact: true }),
  ).toBeVisible();
  await page.locator("#entry-60").scrollIntoViewIfNeeded();
  const scroll = await page.evaluate(() => window.scrollY);
  state.latest = 121;
  await page.clock.fastForward(11000);
  await expect(
    page.getByRole("button", { name: "New entries (1)", exact: true }),
  ).toBeVisible();
  expect(await page.evaluate(() => window.scrollY)).toBe(scroll);
  await expect(
    page.getByRole("article", { name: "Entry 121", exact: true }),
  ).toHaveCount(0);
  await page
    .getByRole("button", { name: "New entries (1)", exact: true })
    .click();
  await expect(
    page.getByRole("article", { name: "Entry 121", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "New entries (1)", exact: true }),
  ).toHaveCount(0);
});

test("expired transcript paging refreshes its anchor and ended instances retain their Conversation link", async ({
  page,
}) => {
  const state = await conversationsFixture(page);
  await page.goto(`instances/${instances[1].id}`);
  await page
    .getByRole("link", { name: "Open Conversation", exact: true })
    .click();
  await expect(
    page.getByRole("article", { name: "Entry 120", exact: true }),
  ).toBeVisible();
  state.expired = true;
  await page
    .getByRole("button", { name: "Older entries", exact: true })
    .first()
    .click();
  await expect(page.getByRole("alert")).toContainText(
    "Transcript snapshot expired",
  );
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(
    page.getByRole("article", { name: "Entry 120", exact: true }),
  ).toBeVisible();
  expect(new URL(page.url()).searchParams.has("window")).toBeFalsy();
});
