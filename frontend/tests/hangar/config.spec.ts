import { test, expect, type Page, type Route } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { endpoint, fixture, nodes, themes, initialTheme } from "./fixture";

function respond(route: Route, body: unknown, status = 200, etag?: string) {
  return route.fulfill({
    status,
    contentType: "application/json",
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Expose-Headers": "ETag",
      ...(etag ? { ETag: etag } : {}),
    },
    body: JSON.stringify(body),
  });
}

async function configFixture(page: Page) {
  await fixture(page);
  const state = {
    conflict: false,
    lost: false,
    values: new Map(
      nodes
        .slice(0, 2)
        .map((node) => [node.id, { revision: 1, heartbeat: 10 }]),
    ),
    commands: [] as {
      key: string;
      etag: string;
      body: {
        target: { id: string };
        changes: { heartbeat_interval_seconds: number };
      };
    }[],
    receipts: new Map<string, object>(),
  };
  await page.route(`${endpoint}/config**`, async (route) => {
    const request = route.request();
    if (request.method() === "GET") {
      const target =
        new URL(request.url()).searchParams.get("node_id") || nodes[0].id;
      const value = state.values.get(target)!;
      return respond(
        route,
        {
          target: { service: "hangar", id: target },
          revision: value.revision,
          observed_at: "2026-12-06T08:00:00Z",
          settings: [
            {
              key: "heartbeat_interval_seconds",
              label: "Heartbeat interval",
              type: "number",
              unit: "seconds",
              min: 1,
              max: 300,
              choices: null,
              default: 10,
              effective: value.heartbeat,
              pending: null,
              mutable: true,
              restart_required: false,
            },
          ],
          drift: {
            different: true,
            observed_nodes: nodes.slice(0, 2).map((node, index) => ({
              node: { id: node.id, label: `owner@${node.ssh.host}` },
              handles: { discord: index ? "different-handle" : "commander" },
              observed_at: "2026-12-06T08:00:00Z",
            })),
            unknown_nodes: [
              {
                node: { id: nodes[2].id, label: "owner@endurance" },
                reason: "offline",
              },
            ],
          },
        },
        200,
        `"config-${target}-${value.revision}"`,
      );
    }
    expect(request.method()).toBe("PATCH");
    const command = {
      key: request.headers()["idempotency-key"],
      etag: request.headers()["if-match"],
      body: request.postDataJSON(),
    };
    state.commands.push(command);
    if (state.receipts.has(command.key))
      return respond(route, state.receipts.get(command.key));
    const value = state.values.get(command.body.target.id)!;
    if (state.conflict) {
      state.conflict = false;
      value.revision++;
      return respond(
        route,
        {
          code: "config_changed",
          message: "Config changed since it was read",
          current_revision: value.revision,
        },
        412,
      );
    }
    value.revision++;
    value.heartbeat = command.body.changes.heartbeat_interval_seconds;
    const result = {
      state: "applied",
      target: command.body.target,
      revision: value.revision,
      keys: ["heartbeat_interval_seconds"],
    };
    state.receipts.set(command.key, result);
    if (state.lost) {
      state.lost = false;
      return respond(
        route,
        {
          code: "response_unavailable",
          message: "Reply was lost after acceptance",
        },
        503,
      );
    }
    return respond(route, result);
  });
  return state;
}

for (const theme of themes) {
  test(`${theme} node-targeted Config displays drift, retains a conflicting draft and confirms the exact effective revision`, async ({
    page,
  }, info) => {
    const state = await configFixture(page);
    await initialTheme(page, theme);
    await page.goto("config");
    await expect(page.getByLabel("Commander handle drift")).toContainText(
      "Mappings differ",
    );
    await expect(page.getByLabel("Commander handle drift")).toContainText(
      "Unknown · Offline",
    );
    await page
      .getByRole("combobox", { name: "Target node", exact: true })
      .selectOption(nodes[1].id);
    await expect(
      page.getByRole("heading", {
        name: "owner@endeavour · Revision 1",
        exact: true,
      }),
    ).toBeVisible();
    const setting = page.getByLabel("Heartbeat interval (seconds)");
    await setting.fill("13");
    await expect(
      page.getByRole("combobox", { name: "Target node", exact: true }),
    ).toBeDisabled();
    await expect(
      page.getByRole("button", { name: "Connect", exact: true }),
    ).toBeDisabled();
    state.conflict = true;
    await page
      .getByRole("button", { name: "Review changes", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toContainText("owner@endeavour");
    await expect(page.getByRole("dialog")).toContainText(nodes[1].id);
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({ path: info.outputPath("config-review-wide.png") });
    await page.setViewportSize({ width: 390, height: 844 });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    await page.screenshot({
      path: info.outputPath("config-review-narrow.png"),
    });
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText(
      "Config changed since it was read",
    );
    await expect(setting).toHaveValue("13");
    await page
      .getByRole("button", { name: "Review changes", exact: true })
      .click();
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    await expect(page.getByRole("status")).toContainText(
      "Configuration applied and read back",
    );
    await expect(
      page.getByRole("heading", {
        name: "owner@endeavour · Revision 3",
        exact: true,
      }),
    ).toBeVisible();
    expect(state.values.get(nodes[0].id)).toEqual({
      revision: 1,
      heartbeat: 10,
    });
    expect(state.values.get(nodes[1].id)).toEqual({
      revision: 3,
      heartbeat: 13,
    });
    expect(state.commands[0].body.target.id).toBe(nodes[1].id);
    expect(state.commands[1].key).not.toBe(state.commands[0].key);
    expect(state.commands[1].etag).toBe(`"config-${nodes[1].id}-2"`);
  });
}

test("an uncertain Config response locks its target and retries the original command", async ({
  page,
}) => {
  const state = await configFixture(page);
  await page.goto(`config?node_id=${nodes[1].id}`);
  await page.getByLabel("Heartbeat interval (seconds)").fill("17");
  state.lost = true;
  await page
    .getByRole("button", { name: "Review changes", exact: true })
    .click();
  await page.getByRole("button", { name: "Apply", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Reply was lost");
  await expect(
    page.getByRole("combobox", { name: "Target node", exact: true }),
  ).toBeDisabled();
  await page.getByRole("link", { name: "Nodes", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: "Finish configuration update" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Discard and leave", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Keep editing", exact: true }).click();
  await page.getByRole("button", { name: "Retry update", exact: true }).click();
  await expect(page.getByRole("status")).toContainText(
    "Configuration applied and read back",
  );
  expect(state.commands).toHaveLength(2);
  expect(state.commands[1]).toEqual(state.commands[0]);
  expect(state.values.get(nodes[1].id)).toEqual({ revision: 2, heartbeat: 17 });
});

test("navigation requires discarding an unsaved node draft and never applies it to another target", async ({
  page,
}) => {
  const state = await configFixture(page);
  await page.goto(`config?node_id=${nodes[1].id}`);
  await page.getByLabel("Heartbeat interval (seconds)").fill("19");
  await page.getByRole("link", { name: "Nodes", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: "Discard configuration draft?" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Keep editing", exact: true }).click();
  await expect(page.getByLabel("Heartbeat interval (seconds)")).toHaveValue(
    "19",
  );
  await page.getByRole("link", { name: "Nodes", exact: true }).click();
  await page
    .getByRole("button", { name: "Discard and leave", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Nodes", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Config", exact: true }).click();
  await expect(page.getByLabel("Heartbeat interval (seconds)")).toHaveValue(
    "10",
  );
  expect(state.commands).toHaveLength(0);
});
