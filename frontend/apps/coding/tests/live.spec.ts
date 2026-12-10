import { once } from "node:events";
import { createServer, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { expect, test } from "@playwright/test";
import type { CodingSnapshot, Decision, TurnReceipt } from "../src/models";

const instance = {
  id: "c8c641f4-ab67-4b0f-9c71-2328a6a9fda3",
  label: "Release check",
  node: { id: "buran", label: "Buran" },
  group: { id: "direct", label: "Direct Coding" },
  base_group: "direct",
  workspace: "/srv/work/release",
  project_id: null,
  connector: "codex",
  model: "gpt-5",
  status: "running",
  reachability: "reachable",
  conversation_id: "dc447f30-a945-4c49-af02-a29cfa175024",
  ended_at: null,
};
const offline = {
  ...instance,
  id: "26d14b45-2133-49a3-8656-1d2b7dcb2516",
  label: "Spare node thread",
  reachability: "offline",
  conversation_id: "e717860a-7336-4fa1-a989-a35aac1b7339",
};
const turn: TurnReceipt = {
  request_id: "5f619943-7399-498d-b245-dda5cc1793f3",
  instance_id: instance.id,
  conversation_id: instance.conversation_id,
  input_entry_id: "input",
  output_entry_id: null,
  state: "running",
  stop_reason: null,
  error_code: null,
  created_at: "2025-01-01T00:00:00Z",
};
const decision: Decision = {
  id: "approval",
  request_id: turn.request_id,
  question_entry_id: "question",
  prompt: {
    title: "Write access",
    detail: "Write /srv/work/release/notes.txt",
    choices: [
      { id: "once", label: "Allow once" },
      { id: "deny", label: "Deny" },
    ],
    allow_text: false,
  },
  choice: null,
  answer_entry_id: null,
  closed: false,
};

test("routes live approval and retries to the named turn, reconciles history and detaches on navigation", async ({
  page,
}) => {
  let snapshot: CodingSnapshot = {
    actions: ["steer", "interrupt", "answer"],
    turn,
    task_id: null,
    requests: [decision],
    text: "Starting the build.",
  };
  const streams = new Set<ServerResponse>();
  function event(stream: ServerResponse, name: string, body: object) {
    stream.write(`event: ${name}\ndata: ${JSON.stringify(body)}\n\n`);
  }
  function publish(next: CodingSnapshot) {
    snapshot = next;
    for (const stream of streams) event(stream, "snapshot", next);
  }
  const server = createServer((request, response) => {
    response.writeHead(200, {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache",
      "Access-Control-Allow-Origin": "*",
    });
    if (request.url?.includes(offline.id)) {
      event(response, "unavailable", {
        code: "node_unreachable",
        message: "Spare node is unreachable.",
      });
      response.end();
      return;
    }
    streams.add(response);
    response.on("close", () => streams.delete(response));
    event(response, "snapshot", snapshot);
  }).listen(0, "127.0.0.1");
  await once(server, "listening");
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}/api/v1`;
  const interrupted: string[] = [];
  let closedDecision: Decision | null = null;
  try {
    await page.route("**/coding/config.js", (route) =>
      route.fulfill({
        contentType: "text/javascript",
        body: `window.WINGMAN_CONFIG = {apiBase:${JSON.stringify(base)},allowInsecureHttp:true};`,
      }),
    );
    await page.route(`${base}/**`, (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname.slice("/api/v1/".length);
      if (path.endsWith("/events")) return route.continue();
      if (path === "meta")
        return route.fulfill({
          json: {
            service: "hangar",
            api_major: 1,
            deployment: { id: "cluster", label: "Test cluster" },
            public_web_bases: { formation: null, file_store: null },
          },
        });
      if (path === "instances")
        return route.fulfill({
          json: { items: [instance, offline], next_cursor: null },
        });
      if (path === `instances/${instance.id}`)
        return route.fulfill({ json: instance });
      if (path === `instances/${offline.id}`)
        return route.fulfill({ json: offline });
      if (path === `instances/${instance.id}/coding`)
        return route.fulfill({ json: snapshot });
      if (path === `instances/${offline.id}/coding`)
        return route.fulfill({
          json: { actions: [], turn: null, requests: [], task_id: null },
        });
      if (
        path ===
        `instances/${instance.id}/turns/${turn.request_id}/requests/${decision.id}/answer`
      ) {
        expect(request.postDataJSON()).toEqual({ choice: "once" });
        expect(request.headers()["idempotency-key"]).toMatch(/^[0-9a-f-]{36}$/);
        closedDecision = {
          ...decision,
          closed: true,
          choice: "once",
          answer_entry_id: "answer",
        };
        return route.fulfill({ json: closedDecision });
      }
      if (
        path === `instances/${instance.id}/turns/${turn.request_id}/interrupt`
      ) {
        interrupted.push(request.headers()["idempotency-key"]);
        expect(request.postDataJSON()).toEqual({});
        if (interrupted.length === 1)
          return route.fulfill({
            status: 503,
            json: { message: "Receipt unavailable." },
          });
        return route.fulfill({
          status: 202,
          json: {
            instance_id: instance.id,
            request_id: turn.request_id,
            action: "interrupt",
            state: "target_finished",
            input_entry_id: null,
          },
        });
      }
      if (path === `instances/${instance.id}/turns/${turn.request_id}/steer`) {
        expect(request.postDataJSON()).toEqual({ text: "Check Linux first." });
        return route.fulfill({
          status: 202,
          json: {
            instance_id: instance.id,
            request_id: turn.request_id,
            action: "steer",
            state: "delivered",
            input_entry_id: "steer",
          },
        });
      }
      const items = path.includes(offline.conversation_id)
        ? [{ id: "offline-history", text: "Saved on the spare node." }]
        : snapshot.turn?.output_entry_id
          ? [
              {
                id: snapshot.turn.output_entry_id,
                text: "The build was interrupted.",
              },
            ]
          : [];
      if (path.startsWith("conversations/"))
        return route.fulfill({
          json: {
            items: items.map((entry, index) => ({
              ...entry,
              sequence: index + 1,
              kind: "output",
              actor: { kind: "agent" },
              at: turn.created_at,
              attachments: [],
              task_ref: null,
            })),
            previous_cursor: null,
            next_cursor: null,
          },
        });
      throw new Error(`Unexpected request ${path}`);
    });
    await page.goto(`./${instance.id}`);
    await expect(page.getByText("Starting the build.")).toBeVisible();
    publish({ ...snapshot, text: "Building the release." });
    await expect(page.getByText("Building the release.")).toHaveCount(1);
    await expect(page.getByText("Starting the build.")).toHaveCount(0);
    for (const stream of streams) stream.end();
    streams.clear();
    publish({ ...snapshot, text: "Resumed the live view." });
    await expect(page.getByText("Resumed the live view.")).toBeVisible();
    await page.getByRole("button", { name: "Allow once" }).click();
    await expect(page.getByText("Answered · Allow once")).toBeHidden();
    await page
      .locator("summary")
      .filter({ hasText: /^Past decisions/ })
      .click();
    await expect(page.getByText("Answered · Allow once")).toBeVisible();
    if (!closedDecision) throw new Error("The approval POST did not complete");
    publish({
      ...snapshot,
      requests: [closedDecision],
      actions: ["steer", "interrupt"],
    });
    await page
      .getByRole("textbox", { name: "Steer turn" })
      .fill("Check Linux first.");
    await page.getByRole("button", { name: "Send update" }).click();
    await expect(page.getByText("Update delivered")).toBeVisible();
    await page.getByRole("button", { name: "Interrupt turn" }).click();
    await expect(page.getByRole("alert")).toContainText(
      "Retry targets the original turn.",
    );

    const next: TurnReceipt = {
      ...turn,
      request_id: "21ec57a4-901e-4641-80ec-de3c3adda571",
      created_at: "2025-01-01T00:03:00Z",
    };
    publish({
      ...snapshot,
      turn: next,
      requests: [],
      text: "The build was interrupted.",
    });
    await expect(page.getByText("The build was interrupted.")).toBeVisible();
    await page
      .getByRole("button", { name: "Retry interrupt · 5f619943" })
      .click();
    await expect(
      page.getByText("The targeted turn already finished"),
    ).toBeVisible();
    expect(interrupted).toHaveLength(2);
    expect(interrupted[0]).toBe(interrupted[1]);
    publish({
      ...snapshot,
      actions: ["send"],
      turn: {
        ...next,
        state: "completed",
        stop_reason: "cancelled",
        output_entry_id: "final",
      },
      text: "",
    });
    await expect(page.getByText("Turn cancelled")).toBeVisible();
    await expect(page.locator("li#entry-1")).toContainText(
      "The build was interrupted.",
    );
    await expect(page.getByText("The build was interrupted.")).toHaveCount(1);

    await page.getByRole("link", { name: /Spare node thread/ }).click();
    await expect(
      page.getByText("Spare node is unreachable. Retrying live updates."),
    ).toBeVisible();
    await expect(page.getByText("Saved on the spare node.")).toBeVisible();
    await expect(page.getByText("The build was interrupted.")).toHaveCount(0);
    await expect.poll(() => streams.size).toBe(0);
  } finally {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});
