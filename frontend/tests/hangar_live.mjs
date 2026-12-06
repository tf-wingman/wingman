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
try {
  if (state.phase === "membership") {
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
    await expect(page.getByRole("dialog")).toHaveCount(0, { timeout: 15000 });
    await expect(page.locator("tbody tr")).toHaveCount(2);
    const membership = await fetch(`${state.main.url}/nodes`).then((response) =>
      response.json(),
    );
    expect(membership.items.map((node) => node.id).sort()).toEqual(
      [state.main.id, state.secondary.id].sort(),
    );
    await page.screenshot({ path: `${state.root}/live-nodes.png` });
    writeFileSync(
      `${state.root}/membership-browser.json`,
      JSON.stringify({
        secondary_id: state.secondary.id,
        membership_revision: membership.membership_revision,
      }),
    );
  } else throw new Error(`Unknown browser phase: ${state.phase}`);
} finally {
  await context.tracing.stop({
    path: `${state.root}/${state.phase}-trace.zip`,
  });
  await browser.close();
}
