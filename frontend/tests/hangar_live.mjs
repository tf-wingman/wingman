import { chromium, expect } from "@playwright/test";
import { createHash, X509Certificate } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { userInfo } from "node:os";

const state = JSON.parse(process.env.WINGMAN_HANGAR_ACCEPTANCE);
const certificate = new X509Certificate(readFileSync(state.certificate));
const pin = createHash("sha256")
  .update(certificate.publicKey.export({ type: "spki", format: "der" }))
  .digest("base64");
const browser = await chromium.launch({
  executablePath: "/usr/bin/chromium",
  args: [`--ignore-certificate-errors-spki-list=${pin}`],
});
const context = await browser.newContext({
  baseURL: state.web_base,
  viewport: { width: 1440, height: 1000 },
});
const page = await context.newPage();
await context.tracing.start({ screenshots: true, snapshots: true });
async function get(path, node = state.main) {
  const response = await fetch(`${node.url}/${path}`);
  if (!response.ok)
    throw new Error(`${path}: ${response.status} ${await response.text()}`);
  return response.json();
}
const saveResult = (result) =>
  writeFileSync(
    `${state.root}/${state.phase}-browser.json`,
    JSON.stringify(result, null, 2),
  );
async function saveDefinition() {
  await page
    .getByRole("button", { name: "Save definition", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toHaveCount(0, { timeout: 15000 });
}
try {
  if (state.phase === "membership") {
    const adds = [];
    await page.route(`${state.main.url}/nodes`, async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      adds.push({
        key: route.request().headers()["idempotency-key"],
        etag: route.request().headers()["if-match"],
        body: route.request().postDataJSON(),
      });
      const response = await route.fetch();
      expect(response.status()).toBe(201);
      if (adds.length === 1) return route.abort("connectionreset");
      await route.fulfill({ response });
    });
    await page.goto("nodes");
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await page.getByRole("button", { name: "Add node", exact: true }).click();
    await page
      .getByRole("textbox", { name: "SSH username", exact: true })
      .fill(userInfo().username);
    await page
      .getByRole("textbox", { name: "SSH hostname", exact: true })
      .fill("127.0.0.1");
    await page
      .getByRole("spinbutton", { name: "SSH port", exact: true })
      .fill(String(state.secondary.ssh_port));
    await page
      .getByRole("textbox", { name: "SSH identity reference", exact: true })
      .fill("fleet");
    await page
      .getByRole("textbox", { name: "Hangar HTTPS API base", exact: true })
      .fill(state.secondary.url);
    await page
      .getByRole("button", { name: "Verify installation", exact: true })
      .click();
    await expect(
      page.getByRole("button", {
        name: "Approve fingerprint and verify",
        exact: true,
      }),
    ).toBeVisible({ timeout: 15000 });
    await page.screenshot({ path: `${state.root}/live-fingerprint.png` });
    await page
      .getByRole("button", {
        name: "Approve fingerprint and verify",
        exact: true,
      })
      .click();
    await expect(
      page.getByRole("heading", {
        name: `${userInfo().username}@${state.secondary.hostname}`,
        exact: true,
      }),
    ).toBeVisible({ timeout: 15000 });
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Add node", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Retry adding node", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toHaveCount(0, { timeout: 15000 });
    expect(adds).toHaveLength(2);
    expect(adds[1]).toEqual(adds[0]);
    await expect(page.locator("tbody tr")).toHaveCount(2);
    const membership = await fetch(`${state.main.url}/nodes`).then((response) =>
      response.json(),
    );
    expect(membership.items.map((node) => node.id).sort()).toEqual(
      [state.main.id, state.secondary.id].sort(),
    );
    expect(membership.membership_revision).toBe(2);
    await page.screenshot({ path: `${state.root}/live-nodes.png` });
    writeFileSync(
      `${state.root}/membership-browser.json`,
      JSON.stringify({
        secondary_id: state.secondary.id,
        membership_revision: membership.membership_revision,
        lost_response_replayed: true,
      }),
    );
  } else if (state.phase === "catalog") {
    await page.goto(`harnesses/${state.harness_id}`);
    await page.getByRole("button", { name: "Clone", exact: true }).click();
    await page
      .getByRole("textbox", { name: "Name", exact: true })
      .fill("Web Codex backend");
    await page
      .getByRole("combobox", { name: "Coding tool connector", exact: true })
      .fill("codex");
    await page
      .getByRole("combobox", { name: "Default model", exact: true })
      .fill("gpt-6.1-terra");
    await page
      .getByRole("combobox", { name: "Reasoning effort", exact: true })
      .fill("low");
    await saveDefinition();
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await page
      .getByRole("textbox", { name: "Description", exact: true })
      .fill("Native Codex profile for browser acceptance");
    await saveDefinition();
    const profile = (await get("harnesses?limit=100")).items.find(
      (row) => row.name === "Web Codex backend",
    );
    expect(profile.revision).toBe(2);
    expect(profile.origin).toBe("custom");
    expect((await get(`harnesses/${state.harness_id}`)).revision).toBe(1);
    const source = (await get("groups?limit=100")).items.find(
      (row) => row.base_group === "drone" && row.origin === "built_in",
    );
    await page.goto(`groups/${source.id}`);
    await page.getByRole("button", { name: "Clone", exact: true }).click();
    await page
      .getByRole("textbox", { name: "Name", exact: true })
      .fill("Web Drone copy");
    await saveDefinition();
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await page
      .getByRole("textbox", { name: "Description", exact: true })
      .fill("Independent custom Drone responsibility");
    await saveDefinition();
    const group = (await get("groups?limit=100")).items.find(
      (row) => row.name === "Web Drone copy",
    );
    expect(group.base_group).toBe("drone");
    expect(group.revision).toBe(2);
    await page.getByRole("button", { name: "Remove", exact: true }).click();
    await page
      .getByRole("button", { name: "Remove definition", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect((await get(`groups/${group.id}`)).retired_at).not.toBeNull();
    expect((await get(`groups/${source.id}`)).revision).toBe(1);
    saveResult({
      codex_harness_id: profile.id,
      profile_revision: profile.revision,
      retired_custom_group_id: group.id,
    });
  } else if (state.phase === "inspection") {
    const task = state.work.tasks[0];
    await page.goto("conversations");
    await page
      .getByRole("searchbox", { name: "Search stored entries", exact: true })
      .fill(task.marker);
    await page
      .getByRole("textbox", { name: "Task ID", exact: true })
      .fill(task.id);
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await page.getByRole("link", { name: "Entry 1", exact: true }).click();
    await expect(page.locator(".transcript")).toContainText(task.marker);
    await expect(page.locator(".transcript")).toContainText(
      state.secondary.hostname,
    );
    await expect(page.locator(".transcript")).toContainText(task.id);
    await page.screenshot({
      path: `${state.root}/live-transcript.png`,
      fullPage: true,
    });
    const codex = await get(`instances/${state.work.codex.id}`);
    await page.goto(`harnesses/${codex.harness.id}`);
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await page
      .getByRole("textbox", { name: "Description", exact: true })
      .fill("New defaults apply only to future bindings");
    await saveDefinition();
    expect((await get(`harnesses/${codex.harness.id}`)).revision).toBe(3);
    expect((await get(`instances/${codex.id}`)).bound_revisions.harness).toBe(
      2,
    );
    await page.goto(`config?node_id=${state.secondary.id}`);
    await page.getByLabel("Heartbeat interval (seconds)").fill("3");
    await page
      .getByRole("button", { name: "Review changes", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toContainText(state.secondary.id);
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    await expect
      .poll(
        async () => {
          const retry = page.getByRole("button", {
            name: "Retry update",
            exact: true,
          });
          if (await retry.isVisible()) await retry.click();
          return page.locator(".success").allTextContents();
        },
        { timeout: 15000 },
      )
      .toContain("Configuration applied and read back.");
    const config = await get(
      `config?node_id=${state.secondary.id}`,
      state.secondary,
    );
    expect(
      config.settings.find((row) => row.key === "heartbeat_interval").effective,
    ).toBe(3);
    const commander = await get("commander");
    await page.goto("commander");
    const total = commander.metrics.find(
      (row) => row.code === "total_tokens_7d",
    );
    expect(total.eligible_count).toBe(2);
    await expect(page.locator(".primary-instrument")).toContainText(
      total.value === null ? "—" : total.value.toLocaleString(),
    );
    await expect(page.locator(".primary-instrument")).toContainText(
      `${total.reporting_count}/${total.eligible_count} turns reporting`,
    );
    await page.screenshot({
      path: `${state.root}/live-commander.png`,
      fullPage: true,
    });
    saveResult({
      task_id: task.id,
      secondary_config_revision: config.revision,
      total,
      bound_harness_revision: codex.bound_revisions.harness,
    });
  } else if (state.phase === "retirement") {
    await page.goto(`nodes/${state.secondary.id}`);
    await page
      .getByRole("button", { name: "Remove membership", exact: true })
      .click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText(`${userInfo().username}@127.0.0.1`);
    await expect(dialog).toContainText(`SSH port: ${state.secondary.ssh_port}`);
    await expect(dialog).toContainText(state.coordinator.label);
    await expect(dialog.getByLabel("Hosted instances")).toContainText(
      state.worker.label,
    );
    await dialog
      .getByRole("button", { name: "Remove membership", exact: true })
      .click();
    await expect
      .poll(
        async () => {
          const retry = page.getByRole("button", {
            name: "Retry removal",
            exact: true,
          });
          if (await retry.isVisible()) await retry.click();
          return page.getByRole("dialog").count();
        },
        { timeout: 15000 },
      )
      .toBe(0);
    await expect(page.getByLabel("Node details")).toContainText(
      "Membership retired",
    );
    const retired = await get(`nodes/${state.secondary.id}`);
    expect(retired.retired_at).not.toBeNull();
    expect((await get(`instances/${state.coordinator.id}`)).status).toBe(
      "ended",
    );
    await page
      .getByRole("link", { name: "View instances on this node", exact: true })
      .click();
    await page
      .getByRole("link", { name: state.worker.label, exact: true })
      .click();
    await expect(page.getByLabel("Instance details")).toContainText(
      state.worker.thread_ref,
    );
    await expect(page.getByLabel("Instance details")).toContainText(
      "Thread lost",
    );
    await page
      .getByRole("link", { name: "Open Conversation", exact: true })
      .click();
    await expect(page.locator(".transcript")).toContainText(
      "WEB_OPENCODE_ACCEPTED",
    );
    await page.screenshot({
      path: `${state.root}/live-retired-history.png`,
      fullPage: true,
    });
    saveResult({
      node_id: retired.id,
      retired_at: retired.retired_at,
      retained_worker_id: state.worker.id,
      retained_conversation_id: state.worker.conversation_id,
    });
  } else throw new Error(`Unknown browser phase: ${state.phase}`);
} finally {
  await context.tracing.stop({
    path: `${state.root}/${state.phase}-trace.zip`,
  });
  await browser.close();
}
