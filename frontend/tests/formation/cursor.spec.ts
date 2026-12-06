import { expect, test } from "@playwright/test";
import { endpoint, fixture, uuid } from "./fixture";

test("lane cursors accept equivalent filters in a different URL parameter order", async ({
  page,
}) => {
  await fixture(page);
  const first = page.waitForResponse((response) =>
    response.url().startsWith(endpoint + "/board?"),
  );
  await page.goto(`board?project_id=${uuid(1)}`);
  const board = await (await first).json();
  const cursor = board.lanes.find(
    (lane: { code: string }) => lane.code === "queue",
  ).next_cursor;
  const query = new URLSearchParams({
    lane: "queue",
    project_id: uuid(1),
    limit: "25",
    snapshot: board.snapshot,
    cursor,
  });
  const result = await page.evaluate(async (url) => {
    const response = await fetch(url);
    return { status: response.status, data: await response.json() };
  }, `${endpoint}/tasks?${query}`);
  expect(result.status).toBe(200);
  expect(result.data.snapshot).toBe(board.snapshot);
  expect(result.data.items).toHaveLength(25);
  expect(result.data.items[0].id).toBe(uuid(137));
});
