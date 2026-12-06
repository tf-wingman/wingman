import { test, expect, type Page, type Route } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import {
  endpoint,
  fixture,
  groupId,
  templateId,
  instances,
  themes,
  initialTheme,
} from "./fixture";
import type {
  CatalogRecord,
  Collection,
  Group,
  Harness,
} from "../../apps/hangar/src/catalog-model";

const harnessId = "019b2a9e-c600-7000-8000-000000000203";
const customId = "019b2a9e-c600-7000-8000-000000000501";
const group: Group = {
  id: groupId,
  name: "Drone",
  description: "Perform project work",
  revision: 1,
  origin: "built_in",
  retired_at: null,
  compatible_template_ids: [templateId],
  source_id: null,
  source_revision: null,
  live_usage: 2,
  base_group: "drone",
  cardinality: "many",
  worker_eligible: true,
};
const harness: Harness = {
  id: harnessId,
  name: "Backend profile",
  description: "Perform project work",
  revision: 1,
  origin: "built_in",
  retired_at: null,
  compatible_template_ids: [templateId],
  source_id: null,
  source_revision: null,
  live_usage: 2,
  connector: "opencode",
  instructions: "Work in the project workspace.",
  default_model: "openai/gpt-6.1-sol",
  default_effort: "medium",
  supported_settings: [
    { model: "openai/gpt-6.1-sol", efforts: ["low", "medium"] },
  ],
  capabilities: {},
};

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
function pageOf(items: unknown[]) {
  return {
    items,
    next_cursor: null,
    snapshot: "snapshot",
    as_of: "2026-12-06T08:00:00Z",
  };
}

async function catalogFixture(page: Page, collection: Collection) {
  await fixture(page);
  const source = structuredClone(collection === "groups" ? group : harness);
  const state = {
    source,
    custom: null as CatalogRecord | null,
    conflict: false,
    blocked: false,
    lost: false,
    commands: [] as {
      method: string;
      body: Record<string, unknown>;
      key: string;
      etag: string | undefined;
    }[],
  };
  for (const kind of ["groups", "harnesses"] as const)
    await page.route(`${endpoint}/${kind}?**`, (route) =>
      respond(
        route,
        pageOf(
          kind === collection
            ? [
                state.source,
                ...(state.custom && !state.custom.retired_at
                  ? [state.custom]
                  : []),
              ]
            : [kind === "groups" ? group : harness],
        ),
      ),
    );
  await page.route(`${endpoint}/templates?**`, (route) =>
    respond(
      route,
      pageOf([
        {
          id: templateId,
          name: "Backend Developer",
          compatible_groups: [{ id: groupId, label: "Drone" }],
        },
      ]),
    ),
  );
  await page.route(`${endpoint}/${collection}{,/**}`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(
      `/fleet/api/v1/${collection}`,
      "",
    );
    if (request.method() === "GET") {
      if (!path) return respond(route, pageOf([state.source]));
      const record = path === `/${source.id}` ? state.source : state.custom;
      return respond(route, record, 200, `"definition-${record?.revision}"`);
    }
    const body = request.postDataJSON();
    state.commands.push({
      method: request.method(),
      body,
      key: request.headers()["idempotency-key"],
      etag: request.headers()["if-match"],
    });
    if (state.conflict) {
      state.conflict = false;
      state.custom = {
        ...state.custom!,
        revision: 2,
        description: "Concurrent change",
      };
      return respond(
        route,
        {
          code: "definition_changed",
          message: "Refresh the definition before changing it",
          current_revision: 2,
        },
        412,
      );
    }
    if (state.blocked && request.method() === "DELETE")
      return respond(
        route,
        {
          code: "definition_in_use",
          message: "Live instances still reference this definition",
          blockers: [
            {
              kind: "live_instance",
              id: instances[0].id,
              label: "Idle worker",
            },
          ],
        },
        409,
      );
    const fields = body.definition || body.overrides || body.changes;
    if (fields?.default_model === "unsupported")
      return respond(
        route,
        {
          code: "unsupported_setting",
          message: "Choose settings observed on an installed coding tool",
          fields: [
            {
              path: "default_model",
              reason: "Unavailable from the installed connector",
            },
          ],
        },
        422,
      );
    if (request.method() === "DELETE") {
      state.custom!.retired_at = "2026-12-06T08:00:00Z";
      return respond(route, {
        id: customId,
        revision: state.custom!.revision,
        retired_at: state.custom!.retired_at,
      });
    }
    if (request.method() === "PATCH")
      state.custom = {
        ...state.custom!,
        ...fields,
        revision: state.custom!.revision + 1,
      };
    else if (!state.custom)
      state.custom = {
        ...state.source,
        ...fields,
        id: customId,
        origin: "custom",
        live_usage: 0,
        source_id: path ? source.id : null,
        source_revision: path ? source.revision : null,
      };
    if (state.lost) {
      state.lost = false;
      return route.abort("connectionreset");
    }
    return respond(
      route,
      state.custom,
      request.method() === "POST" ? 201 : 200,
    );
  });
  return state;
}

for (const collection of ["groups", "harnesses"] as const) {
  const label = collection === "groups" ? group.name : harness.name;
  for (const theme of themes) {
    test(`${theme} ${collection}: clone, edit and retire keep the built-in and bound instance revisions unchanged`, async ({
      page,
    }, info) => {
      const state = await catalogFixture(page, collection);
      await initialTheme(page, theme);
      await page.goto(collection);
      await page.getByRole("link", { name: label, exact: true }).click();
      const inspector = page.getByLabel("Definition details");
      if (collection === "harnesses")
        await expect(inspector).toContainText("openai/gpt-6.1-sol");
      await expect(
        inspector.getByRole("button", { name: "Edit", exact: true }),
      ).toHaveCount(0);
      await expect(
        inspector.getByRole("button", { name: "Remove", exact: true }),
      ).toHaveCount(0);
      await inspector
        .getByRole("button", { name: "Clone", exact: true })
        .click();
      await page
        .getByRole("textbox", { name: "Name", exact: true })
        .fill("Custom copy");
      expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
      await page.screenshot({ path: info.outputPath("catalog-form-wide.png") });
      await page.setViewportSize({ width: 390, height: 844 });
      expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
      await page.screenshot({
        path: info.outputPath("catalog-form-narrow.png"),
      });
      await page
        .getByRole("button", { name: "Save definition", exact: true })
        .click();
      await expect(page.getByRole("dialog")).toHaveCount(0);
      await expect(inspector).toContainText("Custom copy");
      expect(state.commands[0].body.source_revision).toBe(1);
      await inspector
        .getByRole("button", { name: "Edit", exact: true })
        .click();
      await page
        .getByRole("textbox", { name: "Description", exact: true })
        .fill("New custom description");
      await expect(page.getByRole("dialog")).toContainText(
        "Existing instances keep their bound revisions",
      );
      await page
        .getByRole("button", { name: "Save definition", exact: true })
        .click();
      await expect(page.getByRole("dialog")).toHaveCount(0);
      await expect(inspector).toContainText("New custom description");
      expect(state.commands[1].etag).toBe('"definition-1"');
      expect(state.source.revision).toBe(1);
      expect(state.source.description).toBe("Perform project work");
      await inspector
        .getByRole("button", { name: "Remove", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Remove definition", exact: true })
        .click();
      await expect(page.getByRole("dialog")).toHaveCount(0);
      await expect(inspector).toContainText("Retired");
      await page.goto(`instances/${instances[0].id}`);
      await expect(page.getByLabel("Instance details")).toContainText(
        "Revision 3",
      );
      expect(state.source.revision).toBe(1);
    });
  }

  test(`${collection}: stale edits preserve the draft and removal exposes live binding blockers`, async ({
    page,
  }) => {
    const state = await catalogFixture(page, collection);
    state.custom = {
      ...state.source,
      id: customId,
      origin: "custom",
      name: "Live custom definition",
    };
    await page.goto(`${collection}/${customId}`);
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await page
      .getByRole("textbox", { name: "Description", exact: true })
      .fill("My retained draft");
    state.conflict = true;
    await page
      .getByRole("button", { name: "Save definition", exact: true })
      .click();
    await expect(page.getByRole("alert")).toContainText(
      "Refresh the definition",
    );
    await expect(
      page.getByRole("textbox", { name: "Description", exact: true }),
    ).toHaveValue("My retained draft");
    await page
      .getByRole("button", { name: "Refresh definition", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toContainText("Revision 2");
    await page
      .getByRole("button", { name: "Save definition", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(state.commands.map((request) => request.etag)).toEqual([
      '"definition-1"',
      '"definition-2"',
    ]);
    expect(state.commands[1].key).not.toBe(state.commands[0].key);
    state.blocked = true;
    await page.getByRole("button", { name: "Remove", exact: true }).click();
    await page
      .getByRole("button", { name: "Remove definition", exact: true })
      .click();
    await expect(page.getByRole("alert")).toContainText(
      "live_instance: Idle worker",
    );
  });
}

test("Add validates harness capabilities and retries a lost create response without duplicate definitions", async ({
  page,
}) => {
  const state = await catalogFixture(page, "harnesses");
  await page.goto("harnesses");
  await page.getByRole("button", { name: "Add harness", exact: true }).click();
  await page
    .getByRole("textbox", { name: "Name", exact: true })
    .fill("New harness");
  await page.getByRole("checkbox", { name: "Backend Developer" }).check();
  await page
    .getByRole("combobox", { name: "Default model", exact: true })
    .fill("unsupported");
  await page
    .getByRole("combobox", { name: "Reasoning effort", exact: true })
    .fill("medium");
  await page
    .getByRole("button", { name: "Save definition", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText(
    "default_model: Unavailable from the installed connector",
  );
  await expect(
    page.getByRole("textbox", { name: "Name", exact: true }),
  ).toHaveValue("New harness");
  await page
    .getByRole("combobox", { name: "Default model", exact: true })
    .fill("openai/gpt-6.1-sol");
  state.lost = true;
  await page
    .getByRole("button", { name: "Save definition", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Retry same command" }),
  ).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Name", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Retry same command" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(state.commands[2]).toEqual(state.commands[1]);
  expect(state.custom?.name).toBe("New harness");
});
