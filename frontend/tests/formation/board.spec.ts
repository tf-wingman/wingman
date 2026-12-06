import { expect, test } from "@playwright/test";
import { fixture, nodes, projects, statuses, uuid } from "./fixture";

test("all thirteen statuses, six lanes, stable paging and browse-only deep links", async ({
  page,
}) => {
  const state = await fixture(page);
  await page.goto("board");
  await expect(
    page.getByRole("heading", { name: "Board", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".board-lane")).toHaveCount(6);
  await expect(
    page.getByLabel("Queue lane").getByLabel("56 tasks", { exact: true }),
  ).toBeVisible();
  await expect(page.locator("[data-task-id]")).toHaveCount(38);
  const ids = await page
    .locator("[data-task-id]")
    .evaluateAll((rows) => rows.map((row) => row.getAttribute("data-task-id")));
  expect(new Set(ids).size).toBe(ids.length);
  const snapshot = [...state.snapshots.keys()][0];
  await page
    .getByLabel("Queue lane")
    .getByRole("button", { name: "Next page" })
    .click();
  await expect(page).toHaveURL(/snapshot=/);
  await expect(
    page
      .getByLabel("Queue lane")
      .getByText("Queued audit 037", { exact: true }),
  ).toBeVisible();
  expect([...state.snapshots.keys()]).toEqual([snapshot]);
  await page
    .getByLabel("Queue lane")
    .getByRole("button", { name: "Next page" })
    .click();
  await expect(
    page.getByLabel("Queue lane").getByText("6 loaded", { exact: true }),
  ).toBeVisible();
  await page.goBack();
  await expect(
    page
      .getByLabel("Queue lane")
      .getByText("Queued audit 037", { exact: true }),
  ).toBeVisible();
  await page
    .getByLabel("Queue lane")
    .getByRole("button", { name: "Previous", exact: true })
    .click();
  await expect(
    page
      .getByLabel("Queue lane")
      .getByText("created · audit ledger", { exact: true }),
  ).toBeVisible();
  await page.locator(`[data-task-id="${uuid(103)}"]`).click();
  await expect(page).toHaveURL(new RegExp(`/tasks/${uuid(103)}`));
  await expect(
    page.getByRole("heading", { name: "Assignments", exact: true }),
  ).toBeVisible();
  await expect(
    page
      .getByLabel("Immutable assignments")
      .getByText("Worker 4", { exact: true }),
  ).toHaveCount(3);
  await page.reload();
  await expect(page.getByLabel("Original payload")).toContainText(
    "Review the ledger",
  );
  await page.getByRole("link", { name: "Back to board" }).click();
  await expect(page.locator(`[data-task-id="${uuid(103)}"]`)).toHaveClass(
    /selected/,
  );
  state.records.find((row) => row.card.id === uuid(103))!.card.status = "done";
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(
    page.getByLabel("Closed lane").locator(`[data-task-id="${uuid(103)}"]`),
  ).toHaveClass(/selected/);
  await expect(
    page.getByLabel("Review lane").locator(`[data-task-id="${uuid(103)}"]`),
  ).toHaveCount(0);
  expect(new Set(state.methods)).toEqual(new Set(["GET"]));
  expect(statuses).toHaveLength(13);
});

test("participant, role and node refer to the same assignment; historical unknown host stays readable", async ({
  page,
}) => {
  const state = await fixture(page);
  await page.goto("board");
  await page
    .getByLabel("Participant", { exact: true })
    .selectOption(uuid(1010));
  await page.getByLabel("Role", { exact: true }).selectOption("tester");
  await page
    .getByLabel("Assignment node", { exact: true })
    .selectOption(nodes[1].id);
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.locator("[data-task-id]")).toHaveCount(0);
  await page.getByLabel("Role", { exact: true }).selectOption("assignee");
  await page
    .getByLabel("Assignment node", { exact: true })
    .selectOption(nodes[0].id);
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.locator("[data-task-id]")).toHaveCount(1);
  await expect(page.locator("[data-task-id]")).toHaveAttribute(
    "data-task-id",
    uuid(101),
  );
  await page.getByRole("link", { name: "Clear filters" }).click();
  await expect(
    page.getByLabel("Queue lane").getByLabel("56 tasks", { exact: true }),
  ).toBeVisible();
  await page.locator(`[data-task-id="${uuid(112)}"]`).click();
  await expect(page.getByLabel("Immutable assignments")).toContainText(
    "Unknown node",
  );
  expect(new Set(state.methods)).toEqual(new Set(["GET"]));
});

test("project search, independent task totals, detail and filtered board", async ({
  page,
}) => {
  const state = await fixture(page);
  await page.goto("projects");
  await page.getByLabel("Search projects").fill("Ledger");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await page.getByRole("link", { name: "Ledger audit", exact: true }).click();
  await expect(page.getByLabel("Project details")).toContainText(
    "/workspace/ledger",
  );
  await page.getByRole("link", { name: "Open project board" }).click();
  await expect(page.getByLabel("Project", { exact: true })).toHaveValue(
    projects[0].id,
  );
  await expect(
    page.getByLabel("Closed lane").locator(`[data-task-id="${uuid(109)}"]`),
  ).toHaveCount(0);
  await page.getByLabel("Project", { exact: true }).selectOption("");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(
    page.getByLabel("Closed lane").locator(`[data-task-id="${uuid(109)}"]`),
  ).toHaveCount(1);
  state.failBoard = true;
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Board temporarily unavailable",
  );
  await expect(
    page.getByLabel("Closed lane").locator(`[data-task-id="${uuid(109)}"]`),
  ).toHaveCount(1);
  state.failBoard = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("narrow lane picker, keyboard card opening and selected saved phase", async ({
  page,
}) => {
  await fixture(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("board?lane=not-a-lane");
  await expect(page.getByLabel("Lane", { exact: true })).toHaveValue("queue");
  await expect(page.getByLabel("Queue lane")).toBeVisible();
  await page.getByLabel("Lane", { exact: true }).selectOption("on_hold");
  await expect(page.getByLabel("On hold lane")).toBeVisible();
  await expect(page.getByLabel("Queue lane")).toBeHidden();
  const card = page.locator(`[data-task-id="${uuid(107)}"]`);
  await expect(card).toContainText("Saved phase · Fixing");
  await card.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Original payload")).toBeVisible();
  await page.getByRole("link", { name: "Back to board" }).click();
  await expect(page.getByLabel("Lane", { exact: true })).toHaveValue("on_hold");
  await expect(card).toHaveClass(/selected/);
});

test("an expired lane snapshot keeps selection and refreshes all lane cursors together", async ({
  page,
}) => {
  const state = await fixture(page);
  await page.goto(`board?selected=${uuid(103)}`);
  await expect(page.locator("[data-task-id]")).toHaveCount(38);
  const snapshot = [...state.snapshots.keys()][0];
  state.expiredSnapshots.add(snapshot);
  await page
    .getByLabel("Queue lane")
    .getByRole("button", { name: "Next page", exact: true })
    .click();
  await expect(page.getByRole("alert").first()).toContainText(
    "Task snapshot expired",
  );
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.locator(`[data-task-id="${uuid(103)}"]`)).toHaveClass(
    /selected/,
  );
  await expect(
    page.getByLabel("Queue lane").getByLabel("56 tasks", { exact: true }),
  ).toBeVisible();
  expect(new URL(page.url()).searchParams.has("page_queue")).toBe(false);
  expect(state.snapshots.size).toBe(2);
});
