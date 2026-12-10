import { expect, test } from "@playwright/test";
import type { TurnReceipt } from "../src/models";

const instance = {
  id: "4a21f60d-afa0-4864-98d5-4b0fd52edea3",
  label: "Release changes",
  node: { id: "node", label: "buran" },
  group: { id: "direct", label: "Direct Coding" },
  base_group: "direct",
  workspace: "/srv/work/release",
  project_id: null,
  connector: "codex",
  model: "gpt-5",
  effort: "medium",
  status: "idle",
  reachability: "reachable",
  conversation_id: "dd997599-54bb-45c2-abd5-2c9f5cffb105",
  ended_at: null,
};
const turnPath = `instances/${instance.id}/turns`;
const error = {
  code: "temporarily_unavailable",
  message: "Service unavailable.",
};

test("creates a direct thread and recovers a lost admission response with the same key", async ({
  page,
}) => {
  await page.route("**/coding/config.js", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: 'window.WINGMAN_CONFIG = {apiBase: "https://hangar.example/api/v1",fileStoreApiBase:"https://files.example/api/v1"};',
    }),
  );
  const fileHash =
    "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
  let uploads = 0;
  await page.route("https://files.example/api/v1/**", (route) => {
    if (route.request().url().endsWith("/meta")) {
      return route.fulfill({ json: { service: "file_store", api_major: 1 } });
    }
    expect(route.request().url()).toMatch(
      new RegExp(`/files/${fileHash}/content$`),
    );
    expect(route.request().method()).toBe("PUT");
    expect(route.request().postData()).toBe("abc");
    uploads++;
    return route.fulfill({ status: 201, json: { hash: fileHash } });
  });
  let turn: TurnReceipt | null = null;
  let postCount = 0;
  let lookups = 0;
  let submittedKey: string | undefined;
  const attachment = { hash: fileHash, filename: "review.txt" };
  const actor = { kind: "agent", id: instance.id };
  let currentModel = "gpt-5.1";
  let currentEffort = "low";
  let settingsWrites = 0;
  await page.route("https://hangar.example/api/v1/**", (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.slice("/api/v1/".length);
    switch (path) {
      case "meta":
        return route.fulfill({
          json: {
            service: "hangar",
            api_major: 1,
            deployment: { id: "dir", label: "Test Hangar" },
            public_web_bases: { formation: null, file_store: null },
          },
        });
      case "instances":
        if (request.method() === "POST") {
          expect(request.headers()["idempotency-key"]).toMatch(
            /^[0-9a-f-]{36}$/,
          );
          expect(request.postDataJSON()).toEqual({
            actor: { kind: "commander" },
            node_id: "node",
            label: instance.label,
            group_id: "direct",
            template_id: "template",
            harness_id: "compatible",
            workspace: instance.workspace,
            model: "gpt-5.1",
            effort: "low",
          });
          return route.fulfill({
            status: 202,
            json: { ...instance, status: "provisioning" },
          });
        }
        return route.fulfill({
          json: { items: [instance], next_cursor: null },
        });
      case "nodes":
        return route.fulfill({
          json: {
            items: [
              {
                id: "node",
                ssh: { user: "wingman", host: "buran" },
                reachability: "reachable",
                retired_at: null,
              },
            ],
            next_cursor: null,
          },
        });
      case "groups":
        return route.fulfill({
          json: {
            items: [
              {
                id: "direct",
                name: "Direct Coding",
                origin: "built_in",
                base_group: "direct",
                compatible_template_ids: ["template"],
              },
            ],
            next_cursor: null,
          },
        });
      case "templates":
        return route.fulfill({
          json: {
            items: [
              { id: "template", name: "Developer" },
              { id: "coordinator", name: "Coordinator" },
            ],
            next_cursor: null,
          },
        });
      case "harnesses":
        return route.fulfill({
          json: {
            items: [
              {
                id: "compatible",
                name: "Codex harness",
                connector: "codex",
                default_model: "gpt-5",
                default_effort: "medium",
                compatible_template_ids: ["template"],
              },
              {
                id: "compatible-opencode",
                name: "OpenCode profile",
                connector: "opencode",
                default_model: "openai/gpt-test",
                default_effort: "default",
                compatible_template_ids: ["template"],
              },
              {
                id: "unavailable",
                name: "Other harness",
                connector: "opencode",
                default_model: "model",
                compatible_template_ids: ["coordinator"],
              },
            ],
            next_cursor: null,
          },
        });
      case "coding-tools":
        expect(url.searchParams.get("node_id")).toBe("node");
        return route.fulfill({
          json: [
            {
              connector: "codex",
              models: [
                { model: "gpt-5", efforts: ["medium", "high"] },
                { model: "gpt-5.1", efforts: ["low"] },
              ],
            },
            {
              connector: "opencode",
              models: [{ model: "openai/gpt-test", efforts: ["default"] }],
            },
          ],
        });
      case `instances/${instance.id}`:
        return route.fulfill({
          headers: {
            etag: '"thread-version"',
            "access-control-expose-headers": "ETag",
          },
          json: {
            ...instance,
            model: currentModel,
            effort: currentEffort,
          },
        });
      case `instances/${instance.id}/settings`:
        expect(request.method()).toBe("PATCH");
        expect(request.headers()["if-match"]).toBe('"thread-version"');
        expect(request.postDataJSON()).toEqual({
          actor: { kind: "commander" },
          model: "gpt-5",
          effort: "high",
        });
        settingsWrites++;
        currentModel = "gpt-5";
        currentEffort = "high";
        return route.fulfill({
          json: { ...instance, model: currentModel, effort: currentEffort },
        });
      case `instances/${instance.id}/events`:
        return route.fulfill({ status: 503 });
      case `instances/${instance.id}/coding`:
        return route.fulfill({
          json: {
            actions: ["send"],
            turn: lookups > 1 ? turn : null,
            task_id: null,
          },
        });
      case `conversations/${instance.conversation_id}/entries`:
        return route.fulfill({
          json: {
            items:
              lookups <= 1 || !turn
                ? []
                : [
                    {
                      id: turn.input_entry_id,
                      sequence: 1,
                      kind: "input",
                      actor: { kind: "commander" },
                      commander_text: "Review changes",
                      text: "Exact instructions: Review changes",
                      attachments: [attachment],
                      at: turn.created_at,
                    },
                    {
                      id: turn.output_entry_id,
                      sequence: 2,
                      kind: "output",
                      actor,
                      text: "Review complete.",
                      attachments: [],
                      at: turn.created_at,
                    },
                  ],
            previous_cursor: null,
            next_cursor: null,
          },
        });
      case turnPath:
        postCount++;
        submittedKey = request.headers()["idempotency-key"];
        expect(request.postDataJSON()).toEqual({
          text: "Review changes",
          attachments: [attachment],
        });
        turn = {
          request_id: submittedKey,
          instance_id: instance.id,
          conversation_id: instance.conversation_id,
          input_entry_id: "in",
          output_entry_id: "out",
          state: "completed",
          error_code: null,
          created_at: "2025-01-01T00:00:00Z",
        };
        return route.fulfill({ status: 503, json: error });
      default:
        if (path === `${turnPath}/${submittedKey}`) {
          lookups++;
          if (lookups === 1) return route.fulfill({ status: 503, json: error });
          return route.fulfill({ json: turn });
        }
        throw new Error(`Unexpected request ${url}`);
    }
  });

  await page.goto("./");
  await page.getByRole("button", { name: "New thread" }).click();
  const dialog = page.getByRole("dialog", { name: "New thread" });
  await dialog.getByLabel("Thread name").fill(instance.label);
  await dialog.getByRole("combobox", { name: "Node" }).selectOption("node");
  await dialog.getByLabel("Workspace on node").fill(instance.workspace);
  await expect(dialog.getByRole("option", { name: "Coordinator" })).toHaveCount(
    0,
  );
  await dialog
    .getByRole("combobox", { name: "Template" })
    .selectOption("template");
  await expect(
    dialog.getByRole("option", { name: /Other harness/ }),
  ).toHaveCount(0);
  const tool = dialog.getByRole("combobox", { name: "Coding tool" });
  await tool.selectOption("opencode");
  await expect(dialog.getByRole("combobox", { name: "Model" })).toHaveValue(
    "openai/gpt-test",
  );
  await tool.selectOption("codex");
  await dialog.getByRole("combobox", { name: "Model" }).selectOption("gpt-5.1");
  await expect(dialog.getByRole("combobox", { name: "Reasoning" })).toHaveValue(
    "low",
  );
  await dialog.getByRole("button", { name: "Create thread" }).click();
  await expect(
    page.getByRole("heading", { name: instance.label }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Codex · gpt-5.1 · Low" }).click();
  const settings = page.getByRole("dialog", { name: "Model settings" });
  await settings.getByRole("combobox", { name: "Model" }).selectOption("gpt-5");
  await settings
    .getByRole("combobox", { name: "Reasoning" })
    .selectOption("high");
  await settings.getByRole("button", { name: "Save settings" }).click();
  await expect(
    page.getByRole("button", { name: "Codex · gpt-5 · High" }),
  ).toBeVisible();
  expect(settingsWrites).toBe(1);
  await page.getByLabel("Message").fill("Review changes");
  await page
    .locator('input[type="file"][aria-label="Attach file"]')
    .setInputFiles({
      name: "review.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("abc"),
    });
  await expect(
    page.getByRole("button", { name: "Remove review.txt" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("could not be confirmed");
  await page.reload();
  await expect(page.getByLabel("Message")).toHaveValue("Review changes");
  await page.getByRole("button", { name: "Retry submission" }).click();
  await expect(page.getByText("Review complete.")).toHaveCount(1);
  await expect(
    page.getByText("Exact instructions: Review changes"),
  ).toBeHidden();
  await expect(page.getByRole("link", { name: "review.txt" })).toHaveAttribute(
    "href",
    `https://files.example/api/v1/files/${fileHash}/content?filename=review.txt`,
  );
  await page.getByText("Prepared input").click();
  await expect(
    page.getByText("Exact instructions: Review changes"),
  ).toBeVisible();
  expect(postCount).toBe(1);
  expect(uploads).toBe(1);
});

test("rejects a misconfigured Hangar endpoint before reading the fleet", async ({
  page,
}) => {
  await page.route("**/coding/config.js", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: 'window.WINGMAN_CONFIG = {apiBase:"https://files.example/api/v1"};',
    }),
  );
  const requests: string[] = [];
  await page.route("https://files.example/api/v1/**", (route) => {
    requests.push(new URL(route.request().url()).pathname);
    return route.fulfill({ json: { service: "file_store", api_major: 1 } });
  });
  await page.goto("./");
  await expect(page.getByRole("alert")).toContainText("expects hangar API 1");
  expect(requests).toEqual(["/api/v1/meta"]);
});
