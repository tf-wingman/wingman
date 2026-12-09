import { expect, test, type Page } from "@playwright/test";

const projectId = "e110cdb2-efd8-4a72-8395-09807f75b186";
const taskId = "9a314268-9525-4826-8912-fe14b4752d08";
const managerId = "a443c6a9-ff47-464f-8684-857441cf3555";
const workerId = "e63034c9-9afc-4b9a-a600-27a35b15b49e";
const testerId = "2586a9a8-fcd8-4194-89f1-2bbd6b1f2379";
const conversationId = "43fce419-43c0-45ec-a4c8-c654a37c276f";
const formationBase = "https://formation.example/formation";
const formationApiBase = "https://formation.example/api/v1";
const hangar = "https://hangar.example/api/v1";
const instance = {
  id: managerId,
  label: "Project Steward",
  node: { id: "node", label: "buran" },
  group: { id: "manager", label: "Project Manager" },
  base_group: "project_manager",
  workspace: "/srv/work/release",
  project_id: projectId,
  connector: "codex",
  model: "gpt-5",
  status: "idle",
  reachability: "reachable",
  conversation_id: conversationId,
  ended_at: null,
};
const worker = {
  ...instance,
  id: workerId,
  label: "Implementer",
  base_group: "drone",
};

async function configure(page: Page, withFormation = true, fileStoreApiBase?: string) {
  await page.route("**/coding/config.js", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: `window.WINGMAN_CONFIG = ${JSON.stringify({
        apiBase: hangar,
        formationApiBase: withFormation ? formationApiBase : undefined,
        fileStoreApiBase,
      })};`,
    }),
  );
  await page.route(`${hangar}/**`, (route) => {
    const path = new URL(route.request().url()).pathname.slice(
      "/api/v1/".length,
    );
    if (path === "meta")
      return route.fulfill({
        json: {
          service: "hangar",
          api_major: 1,
          deployment: { id: "cluster", label: "Test cluster" },
          public_web_bases: { formation: formationBase, file_store: null },
        },
      });
    if (path === "instances")
      return route.fulfill({
        json: { items: [instance, worker], next_cursor: null },
      });
    if (path === `instances/${managerId}`)
      return route.fulfill({ json: instance });
    if (path === `instances/${workerId}`)
      return route.fulfill({ json: worker });
    if (path.endsWith("/events")) return route.fulfill({ status: 503 });
    if (path.endsWith("/coding"))
      return route.fulfill({
        json: {
          actions: [],
          turn: null,
          requests: [],
          task_id: path.includes(workerId) ? taskId : null,
        },
      });
    if (path === `conversations/${conversationId}/entries`)
      return route.fulfill({
        json: {
          items: [
            {
              id: "history",
              sequence: 1,
              kind: "output",
              text: "Saved conversation.",
              at: "2025-01-01T00:00:00Z",
              actor: { kind: "agent" },
              attachments: [],
              task_ref: null,
            },
          ],
          previous_cursor: null,
          next_cursor: null,
        },
      });
    throw new Error(`Unexpected Hangar request ${path}`);
  });
}

test("shows the Coordinator's committed Project and the manager error separately", async ({
  page,
}) => {
  await configure(page);
  const id = "f37056df-2fe1-4bfc-8c8a-94e7b12464ec";
  await page.route(`${hangar}/instances/${id}`, (route) =>
    route.fulfill({
      json: {
        ...instance,
        id,
        label: "Coordinator",
        base_group: "coordinator",
        project_id: null,
      },
    }),
  );
  await page.route(`${hangar}/instances/${id}/coding`, (route) =>
    route.fulfill({
      json: {
        actions: ["send"],
        task_id: null,
        requests: [],
        turn: {
          request_id: "coord-turn",
          instance_id: id,
          conversation_id: conversationId,
          state: "completed",
          input_entry_id: "input",
          output_entry_id: "history",
          error_code: null,
          project_launch: {
            project_id: projectId,
            name: "Release work",
            request_id: "manager-request",
            delegation_state: "rejected",
            delegation_error: "provider_thread_missing",
          },
        },
      },
    }),
  );
  await page.goto(id);
  const result = page.getByLabel("Project creation receipt");
  await expect(result.getByRole("link", { name: "Project created · Release work" })).toHaveAttribute(
    "href",
    `${formationBase}/projects/${projectId}`,
  );
  await expect(result.getByRole("status")).toHaveText(
    "Manager request · rejected · provider thread missing",
  );
  await expect(page.getByText("Turn completed", { exact: true })).toBeVisible();
});

test("recovers the project request and renders its recorded manager and Task", async ({
  page,
}) => {
  await configure(page);
  const keys: string[] = [];
  let posted: object | undefined;
  const receipt = {
    request_id: "17c6233b-336b-45f6-b9fb-7accbd33441a",
    project_id: projectId,
    manager_id: managerId,
    dispatch_id: "dispatch",
    state: "queued",
    task_ids: [],
    conversation_id: conversationId,
    input_entry_id: null,
    output_entry_id: null,
    error_code: null,
  };
  await page.route(`${formationApiBase}/**`, (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.slice("/api/v1/".length);
    if (path === "meta")
      return route.fulfill({ json: { service: "formation", api_major: 1 } });
    if (path === `projects/${projectId}/requests`) {
      if (request.method() !== "POST")
        return route.fulfill({
          json: {
            items: posted ? [receipt] : [],
            next_cursor: null,
          },
        });
      keys.push(request.headers()["idempotency-key"]);
      if (!posted) {
        posted = request.postDataJSON();
        return route.fulfill({
          status: 503,
          json: { message: "The receipt was interrupted." },
        });
      }
      expect(request.postDataJSON()).toEqual(posted);
      return route.fulfill({ status: 202, json: receipt });
    }
    if (path === `projects/${projectId}/requests/${receipt.request_id}`)
      return route.fulfill({
        json: {
          ...receipt,
          state: "completed",
          task_ids: [taskId],
        },
      });
    throw new Error(`Unexpected Formation request ${path}`);
  });
  await page.goto(`./${managerId}`);
  await page
    .getByRole("textbox", { name: "Request for project manager" })
    .fill("Plan the rollout");
  await page.getByRole("button", { name: "Send project request" }).click();
  await expect(page.getByText("The receipt was interrupted.")).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("textbox", { name: "Request for project manager" }),
  ).toHaveValue("Plan the rollout");
  await page.getByRole("button", { name: "Retry project request" }).click();
  const result = page.getByLabel("Project request receipt");
  await expect(result.getByText("Request completed")).toBeVisible();
  await expect(result.getByRole("link", { name: /Task/ })).toHaveAttribute(
    "href",
    `${formationBase}/tasks/${taskId}`,
  );
  await expect(
    result.getByRole("link", { name: "Manager Project Steward" }),
  ).toHaveAttribute("href", `/coding/${managerId}`);
  expect(posted).toEqual({
    actor: { kind: "commander" },
    payload: { comment: "Plan the rollout", attachments: [] },
  });
  expect(keys).toHaveLength(2);
  expect(keys[0]).toBe(keys[1]);
});

test("addresses a Task question exactly and confirms stop before explicit resume", async ({
  page,
}) => {
  const files = "https://files.example/api/v1";
  const attachment = {
    filename: "proof.txt",
    hash: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
  };
  await configure(page, true, files);
  await page.route(`${files}/**`, (route) => {
    const request = route.request();
    if (request.url().endsWith("/meta")) {
      return route.fulfill({ json: { service: "file_store", api_major: 1 } });
    }
    expect(request.url()).toBe(`${files}/files/${attachment.hash}/content`);
    expect(request.method()).toBe("PUT");
    expect(request.postData()).toBe("abc");
    return route.fulfill({ status: 201, json: { hash: attachment.hash } });
  });
  const answerId = "7c4c2454-08fc-4ad2-b764-41c643e4af3c";
  const stopId = "f84f16a0-eb62-4c2f-a695-c74ccf07620c";
  let phase = "testing";
  let stopped = false;
  const writes: { path: string; body: object; key: string }[] = [];
  await page.route(`${formationApiBase}/**`, (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.slice("/api/v1/".length);
    if (path === "meta")
      return route.fulfill({ json: { service: "formation", api_major: 1 } });
    if (path === `tasks/${taskId}`)
      return route.fulfill({
        json: {
          id: taskId,
          project: { id: projectId, label: "Release" },
          effective_payload: { title: "Test package" },
          roles: { tester: { agent: { id: testerId, label: "Verifier" } } },
          active_role: phase === "testing" ? "tester" : null,
          status: phase,
          pause: null,
          stop:
            phase === "stopped_by_user"
              ? { entry_id: stopId, state: stopped ? "confirmed" : "pending" }
              : null,
        },
      });
    if (path === `tasks/${taskId}/questions`)
      return route.fulfill({
        json: {
          items: [
            {
              id: "different-question",
              payload: { comment: "First question" },
            },
            { id: answerId, payload: { comment: "Which variant?" } },
          ],
          next_cursor: null,
        },
      });
    if (request.method() !== "POST")
      throw new Error(`Unexpected formation request ${path}`);
    writes.push({
      path,
      body: request.postDataJSON(),
      key: request.headers()["idempotency-key"],
    });
    if (path.endsWith("/stops")) phase = "stopped_by_user";
    if (path.endsWith("/resumptions")) phase = "testing";
    return route.fulfill({
      status: 201,
      json: { task_id: taskId, entry_id: "recorded", status: phase },
    });
  });

  await page.goto(`./${workerId}`);
  const work = page.getByRole("region", { name: "Task work" });
  await expect(work.getByText(/Active tester/)).toBeVisible();
  await expect(work.getByRole("link", { name: "Verifier" })).toHaveAttribute(
    "href",
    `/coding/${testerId}`,
  );
  await work
    .getByRole("textbox", { name: "Task message" })
    .fill("The package is staged.");
  await work.getByRole("button", { name: "Post task comment" }).click();
  await expect(work.getByRole("textbox", { name: "Task message" })).toHaveValue(
    "",
  );
  expect(writes[0]).toEqual({
    path: `tasks/${taskId}/entries`,
    key: expect.any(String),
    body: {
      actor: { kind: "commander" },
      kind: "comment",
      payload: { comment: "The package is staged.", attachments: [] },
      links: {},
    },
  });
  await work
    .getByRole("combobox", { name: "Reply to task" })
    .selectOption(answerId);
  await work
    .getByRole("textbox", { name: "Task message" })
    .fill("Use the Arch package.");
  await work.getByLabel("Attach file").setInputFiles({
    name: attachment.filename,
    mimeType: "text/plain",
    buffer: Buffer.from("abc"),
  });
  await expect(work.getByRole("button", { name: "Remove proof.txt" })).toBeVisible();
  await work.getByRole("button", { name: "Answer task question" }).click();
  await expect(work.getByRole("textbox", { name: "Task message" })).toHaveValue(
    "",
  );
  expect(writes).toHaveLength(2);
  expect(writes[1]).toEqual({
    path: `tasks/${taskId}/entries`,
    key: expect.any(String),
    body: {
      actor: { kind: "commander" },
      kind: "answer",
      payload: { comment: "Use the Arch package.", attachments: [attachment] },
      links: { question_entry_id: answerId },
    },
  });

  await work.getByRole("button", { name: "Stop task" }).click();
  let dialog = page.getByRole("dialog", { name: "Stop task" });
  await dialog
    .getByRole("textbox", { name: "Reason" })
    .fill("Package not ready");
  await dialog.getByRole("button", { name: "Stop task" }).click();
  await expect(work.getByText(/Stop pending/)).toBeVisible();
  await expect(work.getByRole("button", { name: "Resume task" })).toHaveCount(
    0,
  );
  stopped = true;
  await work.getByRole("button", { name: "Refresh task" }).click();
  await work.getByRole("button", { name: "Resume task" }).click();
  dialog = page.getByRole("dialog", { name: "Resume task" });
  await expect(dialog.getByText(`Interruption ${stopId}`)).toBeVisible();
  await dialog
    .getByRole("textbox", { name: "Reason" })
    .fill("Package is ready");
  await dialog.getByRole("button", { name: "Resume task" }).click();
  await expect(work.getByText(/Task testing/)).toBeVisible();
  expect(writes.slice(2)).toEqual([
    {
      path: `tasks/${taskId}/stops`,
      key: expect.any(String),
      body: { actor: { kind: "commander" }, reason: "Package not ready" },
    },
    {
      path: `tasks/${taskId}/resumptions`,
      key: expect.any(String),
      body: {
        actor: { kind: "commander" },
        reason: "Package is ready",
        interruption_entry_id: stopId,
      },
    },
  ]);
  phase = "done";
  await work.getByRole("button", { name: "Refresh task" }).click();
  await expect(work.getByText("Task done")).toBeVisible();
  await expect(work.getByRole("button", { name: "Stop task" })).toHaveCount(0);
  await expect(work.getByRole("textbox", { name: "Task message" })).toHaveCount(
    0,
  );
});

test("keeps the conversation readable when Formation is unconfigured", async ({
  page,
}) => {
  await configure(page, false);
  await page.goto(`./${managerId}`);
  await expect(page.getByText("Saved conversation.")).toBeVisible();
  await expect(
    page.getByText("Formation actions are unavailable."),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Send project request" }),
  ).toHaveCount(0);
});
