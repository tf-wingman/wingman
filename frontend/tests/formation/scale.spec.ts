import { expect, test } from "@playwright/test";
import { fixture, uuid } from "./fixture";

test("10,000 Tasks keep board cards bounded while paging and filtering at one snapshot", async ({
  page,
}) => {
  const state = await fixture(page);
  const source = state.records[0];
  for (let index = state.records.length; index < 10000; index++) {
    const id = uuid(100000 + index);
    state.records.push({
      ...source,
      card: { ...source.card, id, title: `Scale Task ${index}` },
      detail: { ...source.detail, id },
    });
  }
  await page.goto("board");
  await expect(page.locator(".board-observation")).toContainText(
    "10,000 tasks",
  );
  const queue = page.getByLabel("Queue lane");
  await expect(queue.getByLabel("9987 tasks", { exact: true })).toBeVisible();
  for (let pageIndex = 0; pageIndex < 8; pageIndex++) {
    await expect(page.locator("[data-task-id]")).toHaveCount(38);
    await expect(queue.locator("[data-task-id]")).toHaveCount(25);
    const ids = await page
      .locator("[data-task-id]")
      .evaluateAll((rows) =>
        rows.map((row) => row.getAttribute("data-task-id")),
      );
    expect(new Set(ids).size).toBe(ids.length);
    await queue.getByRole("button", { name: "Next page", exact: true }).click();
    await expect(queue.locator(".lane-cards")).toHaveAttribute(
      "aria-busy",
      "false",
    );
  }
  expect(state.snapshots.size).toBe(1);
  const pages = state.requests.filter((url) =>
    new URL(url).pathname.endsWith("/tasks"),
  );
  expect(pages).toHaveLength(8);
  expect(
    pages.every((url) => new URL(url).searchParams.get("limit") === "25"),
  ).toBe(true);
  await page.getByLabel("Exact status", { exact: true }).selectOption("done");
  await page
    .getByRole("button", { name: "Apply filters", exact: true })
    .click();
  await expect(page.locator("[data-task-id]")).toHaveCount(2);
  expect(new URL(page.url()).searchParams.has("page_queue")).toBe(false);
  expect(new Set(state.methods)).toEqual(new Set(["GET"]));
});
