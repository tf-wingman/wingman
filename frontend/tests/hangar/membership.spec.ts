import { test, expect, type Page, type Route } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { endpoint, fixture, nodes, offlineId } from "./fixture";
import type { VerifiedProbe } from "../../apps/hangar/src/membership";

const fingerprint = "SHA256:operator-confirmed-host-key";
const verified: VerifiedProbe = {
  state: "verified",
  fingerprint,
  probe_id: "019b2a9e-c600-7000-8000-000000000401",
  expires_at: "2026-12-06T08:05:00Z",
  cluster_id: "019b2a9e-c600-7000-8000-000000000300",
  api_major: 1,
  installed: true,
  https_reachable: true,
  node_identity: {
    id: "019b2a9e-c600-7000-8000-000000000402",
    cluster_id: "019b2a9e-c600-7000-8000-000000000300",
    user: "owner",
    host: "buran",
    role: "secondary",
    api_major: 1,
  },
};
function respond(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: "application/json",
    headers: { "Access-Control-Allow-Origin": "*" },
    body: JSON.stringify(body),
  });
}
function failure(route: Route, code: string, message: string, status = 422) {
  return respond(
    route,
    { code, message, fields: [], blockers: [], retryable: false },
    status,
  );
}
async function openAdd(page: Page) {
  await page.goto("nodes");
  await page.getByRole("button", { name: "Add node", exact: true }).click();
  await page.getByRole("textbox", { name: "SSH username" }).fill("owner");
  await page.getByRole("textbox", { name: "SSH hostname" }).fill("buran");
  await page
    .getByRole("textbox", { name: "SSH identity reference" })
    .fill("fleet-admin");
  await page
    .getByRole("textbox", { name: "Hangar HTTPS API base" })
    .fill("https://buran.test/hangar/api/v1");
}
async function approve(page: Page) {
  await page
    .getByRole("button", { name: "Verify installation", exact: true })
    .click();
  await expect(page.getByLabel("SSH verification")).toContainText(fingerprint);
  await page
    .getByRole("button", {
      name: "Approve fingerprint and verify",
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("heading", { name: "owner@buran" }),
  ).toBeVisible();
}
async function probeFixture(page: Page) {
  const requests: { body: Record<string, unknown>; key: string | undefined }[] =
    [];
  await page.route(`${endpoint}/node-probes`, async (route) => {
    const body = route.request().postDataJSON();
    requests.push({ body, key: route.request().headers()["idempotency-key"] });
    await respond(
      route,
      body.approved_fingerprint
        ? verified
        : { state: "confirmation_required", fingerprint },
    );
  });
  return requests;
}

test("Secondary add requires explicit fingerprint approval and restores focus on cancel", async ({
  page,
}) => {
  await fixture(page);
  const probes = await probeFixture(page);
  let adds = 0;
  await page.route(`${endpoint}/nodes`, async (route) => {
    adds++;
    expect(route.request().method()).toBe("POST");
    expect(route.request().postDataJSON()).toEqual({
      actor: { kind: "commander" },
      probe_id: verified.probe_id,
    });
    expect(route.request().headers()["if-match"]).toBe('"membership-1"');
    await respond(route, { ...nodes[1], id: verified.node_identity.id }, 201);
  });
  await openAdd(page);
  await page
    .getByRole("button", { name: "Verify installation", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Approve fingerprint and verify" }),
  ).toBeVisible();
  expect(probes).toHaveLength(1);
  expect(probes[0].body).not.toHaveProperty("approved_fingerprint");
  expect(adds).toBe(0);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page
    .getByRole("button", { name: "Approve fingerprint and verify" })
    .click();
  await expect(
    page.getByRole("heading", { name: "owner@buran" }),
  ).toBeVisible();
  expect(probes[1].body.approved_fingerprint).toBe(fingerprint);
  expect(probes[1].key).not.toBe(probes[0].key);
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Add node", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(adds).toBe(1);
  await expect(
    page.getByRole("button", { name: "Add node", exact: true }),
  ).toBeFocused();
});

test("lost add response retries exactly the accepted command and prevents draft changes or dismissal", async ({
  page,
}) => {
  await fixture(page);
  await probeFixture(page);
  const requests: { body: string | null; key: string; etag: string }[] = [];
  await page.route(`${endpoint}/nodes`, async (route) => {
    requests.push({
      body: route.request().postData(),
      key: route.request().headers()["idempotency-key"],
      etag: route.request().headers()["if-match"],
    });
    if (requests.length === 1) return route.abort("connectionreset");
    await respond(route, nodes[1], 201);
  });
  await openAdd(page);
  await approve(page);
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Add node", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Retry adding node" }),
  ).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "SSH hostname" }),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Cancel", exact: true }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Retry adding node" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(requests).toHaveLength(2);
  expect(requests[1]).toEqual(requests[0]);
});

test("stale membership preserves the verified target and requires a new command after refresh", async ({
  page,
}) => {
  await fixture(page);
  await probeFixture(page);
  let revision = 1;
  const requests: { key: string; etag: string }[] = [];
  await page.route(`${endpoint}/nodes?limit=1`, (route) =>
    respond(route, {
      items: [nodes[0]],
      next_cursor: null,
      snapshot: "snapshot",
      as_of: "2026-12-06T08:00:00Z",
      membership_revision: revision,
      membership_etag: `"membership-${revision}"`,
    }),
  );
  await page.route(`${endpoint}/nodes`, async (route) => {
    requests.push({
      key: route.request().headers()["idempotency-key"],
      etag: route.request().headers()["if-match"],
    });
    if (requests.length === 1) {
      revision = 2;
      return failure(
        route,
        "revision_conflict",
        "Membership changed; refresh before adding",
        412,
      );
    }
    await respond(route, nodes[1], 201);
  });
  await openAdd(page);
  await approve(page);
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Add node", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText("Membership changed");
  await expect(page.getByRole("textbox", { name: "SSH hostname" })).toHaveValue(
    "buran",
  );
  await page.getByRole("button", { name: "Refresh membership" }).click();
  await expect(page.getByRole("dialog")).toContainText("Membership revision 2");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Add node", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(requests[1].key).not.toBe(requests[0].key);
  expect(requests.map((request) => request.etag)).toEqual([
    '"membership-1"',
    '"membership-2"',
  ]);
});

for (const [code, message, status] of [
  ["not_installed", "Hangar is not installed at owner@buran", 422],
  ["ssh_key_changed", "SSH host key changed", 409],
] as const)
  test(`${code} leaves the target available for correction`, async ({
    page,
  }) => {
    await fixture(page);
    await page.route(`${endpoint}/node-probes`, (route) =>
      failure(route, code, message, status),
    );
    await openAdd(page);
    await page.getByRole("button", { name: "Verify installation" }).click();
    await expect(page.getByRole("alert")).toContainText(message);
    await expect(
      page.getByRole("textbox", { name: "SSH hostname" }),
    ).toHaveValue("buran");
    await expect(
      page.getByRole("textbox", { name: "SSH hostname" }),
    ).toBeEnabled();
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "Add node", exact: true }),
    ).toBeFocused();
  });

for (const [code, message] of [
  ["probe_expired", "Probe expired; verify installation again"],
  ["duplicate_node", "This node is already a cluster member"],
] as const)
  test(`${code} preserves the draft and allows reverification`, async ({
    page,
  }) => {
    await fixture(page);
    await probeFixture(page);
    await page.route(`${endpoint}/nodes`, (route) =>
      failure(route, code, message, 409),
    );
    await openAdd(page);
    await approve(page);
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Add node", exact: true })
      .click();
    await expect(page.getByRole("alert")).toContainText(message);
    await page
      .getByRole("button", { name: "Verify again", exact: true })
      .click();
    await expect(
      page.getByRole("textbox", { name: "SSH hostname" }),
    ).toHaveValue("buran");
    await expect(
      page.getByRole("button", { name: "Verify installation" }),
    ).toBeVisible();
  });

test("Main membership is protected before any removal command", async ({
  page,
}) => {
  const methods = await fixture(page);
  await page.goto(`nodes/${nodes[0].id}`);
  await expect(
    page.getByRole("button", { name: "Remove membership" }),
  ).toBeDisabled();
  await expect(page.getByLabel("Node details")).toContainText(
    "Main is protected",
  );
  expect(methods.every((method) => method === "GET")).toBeTruthy();
});

test("removal shows the exact host and live blockers without losing historical instance access", async ({
  page,
}) => {
  await fixture(page);
  await page.route(`${endpoint}/nodes/${offlineId}`, async (route) => {
    if (route.request().method() !== "DELETE") return route.fallback();
    await respond(
      route,
      {
        code: "node_removal_blocked",
        message: "Outstanding work prevents node removal",
        blockers: [{ kind: "task", id: "task-123", label: "Review ledger" }],
        fields: [],
        retryable: false,
      },
      409,
    );
  });
  await page.goto(`nodes/${offlineId}`);
  await page.getByRole("button", { name: "Remove membership" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("owner@endurance");
  await expect(dialog.getByLabel("Hosted instances")).toContainText(
    "Idle worker",
  );
  await expect(dialog.getByLabel("Hosted instances")).toContainText(
    "Ended reviewer",
  );
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await dialog
    .getByRole("button", { name: "Remove membership", exact: true })
    .click();
  await expect(dialog.getByRole("alert")).toContainText("task: Review ledger");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await page.getByRole("link", { name: "View instances on this node" }).click();
  await page.getByRole("link", { name: "Ended reviewer", exact: true }).click();
  await expect(page.getByLabel("Instance details")).toContainText(
    "native-ended-thread",
  );
});

for (const first of ["lost response", "pending"] as const)
  test(`${first} removal replays one command and preserves retired node history`, async ({
    page,
  }) => {
    await fixture(page);
    let retired = false;
    const requests: { key: string; etag: string; body: string | null }[] = [];
    await page.route(`${endpoint}/nodes/${offlineId}`, async (route) => {
      if (route.request().method() === "GET")
        return respond(route, {
          ...nodes[2],
          retired_at: retired ? "2026-12-06T08:00:00Z" : null,
        });
      expect(route.request().method()).toBe("DELETE");
      requests.push({
        key: route.request().headers()["idempotency-key"],
        etag: route.request().headers()["if-match"],
        body: route.request().postData(),
      });
      if (requests.length === 1) {
        if (first === "lost response") {
          retired = true;
          return route.abort("connectionreset");
        }
        return respond(
          route,
          {
            state: "pending",
            node_id: offlineId,
            operation_id: verified.probe_id,
          },
          202,
        );
      }
      retired = true;
      await respond(route, {
        node_id: offlineId,
        retired_at: "2026-12-06T08:00:00Z",
        retired_coordinator_id: null,
        membership_revision: 2,
      });
    });
    await page.goto(`nodes/${offlineId}`);
    await page.getByRole("button", { name: "Remove membership" }).click();
    await expect(page.getByLabel("Hosted instances")).toContainText(
      "Idle worker",
    );
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Remove membership", exact: true })
      .click();
    await expect(
      page.getByRole("button", { name: "Retry removal" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Cancel", exact: true }),
    ).toBeDisabled();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: "Retry removal" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByLabel("Node details")).toContainText(
      "Membership retired",
    );
    expect(requests).toHaveLength(2);
    expect(requests[1]).toEqual(requests[0]);
    await page
      .getByRole("link", { name: "View instances on this node" })
      .click();
    await expect(
      page.getByRole("link", { name: "Ended reviewer", exact: true }),
    ).toBeVisible();
  });
