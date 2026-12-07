import { test, expect, type Locator, type Page } from "@playwright/test";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";

const api = "https://127.0.0.1:59412/files-api/api/v1";
const contract = "Signed agreement.\n".repeat(6000);
const contractHash = createHash("sha256").update(contract).digest("hex");
const ledger = "account,balance\ncash,100\n";
const ledgerHash = createHash("sha256").update(ledger).digest("hex");

test.beforeEach(async ({ context }) => {
  await context.addInitScript((endpoint) => {
    localStorage.setItem("wingman-file_store-endpoint", endpoint);
  }, api);
});

test("live catalog, aliases, original download and deep-link reload", async ({
  page,
}) => {
  const mutations: string[] = [];
  page.on("request", (request) => {
    if (!["GET", "HEAD"].includes(request.method()))
      mutations.push(request.method());
  });
  await page.goto("files?name=ledger.csv");
  await page.getByRole("link", { name: "ledger.csv", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "ledger.csv", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("account,balance\ncash,100", { exact: false }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "opening-balances.csv", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "opening-balances.csv", exact: true }),
  ).toBeVisible();
  const pending = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Download original", exact: true })
    .click();
  const downloaded = await pending;
  expect(downloaded.suggestedFilename()).toBe("opening-balances.csv");
  expect(
    createHash("sha256")
      .update(await readFile((await downloaded.path())!))
      .digest("hex"),
  ).toBe(ledgerHash);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "opening-balances.csv", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Back to files" }).click();
  await expect(page.getByLabel("Filename", { exact: true })).toHaveValue(
    "ledger.csv",
  );
  expect(mutations).toEqual([]);
});

test("large catalog stays paged and truncated preview preserves the original", async ({
  page,
}) => {
  await page.goto("files");
  await expect(page.locator("tbody tr")).toHaveCount(50);
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(50);
  expect(new URL(page.url()).searchParams.has("cursor")).toBeTruthy();
  await page.getByRole("button", { name: "Previous page" }).click();
  await expect(
    page.getByRole("link", { name: "ledger.csv", exact: true }),
  ).toBeVisible();
  await page.goto(`files/${contractHash}?filename=agreement.txt`);
  await expect(
    page.getByText("Excerpt truncated.", { exact: false }),
  ).toBeVisible();
  await expect(page.locator(".preview pre")).not.toHaveText(contract);
  const pending = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Download original", exact: true })
    .click();
  const downloaded = await pending;
  expect(await readFile((await downloaded.path())!, "utf8")).toBe(contract);
});

test("attachment names stay with their object when selecting another row", async ({
  page,
}) => {
  for (const filename of ["ledger.csv", "opening-balances.csv"]) {
    await page.goto(
      `files/${ledgerHash}?availability=available&filename=${filename}`,
    );
    const downloading = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download original" }).click();
    const download = await downloading;
    expect(download.suggestedFilename()).toBe(filename);
    expect(await readFile((await download.path())!, "utf8")).toBe(ledger);
  }
  await page.locator(`a.filename[href*="${contractHash}"]`).click();
  await expect(page).toHaveURL(
    new RegExp(`/files/${contractHash}\\?availability=available$`),
  );
  await expect(
    page.getByRole("heading", { name: "contract.txt", exact: true }),
  ).toBeVisible();
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download original" }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toBe("contract.txt");
  expect(await readFile((await download.path())!, "utf8")).toBe(contract);
});

test("superseded preview cannot replace the selected file", async ({
  page,
}) => {
  let release!: () => void;
  const blocked = new Promise<void>((resolve) => {
    release = resolve;
  });
  let seen!: () => void;
  const received = new Promise<void>((resolve) => {
    seen = resolve;
  });
  await page.route(`**/files/${contractHash}/preview`, async (route) => {
    seen();
    await blocked;
    await route
      .fulfill({
        json: {
          kind: "text",
          state: "ready",
          text: "STALE PREVIEW",
          truncated: false,
        },
      })
      .catch(() => {});
  });
  await page.goto(`files/${contractHash}`);
  await received;
  await page.getByRole("link", { name: "ledger.csv", exact: true }).click();
  await expect(page.locator(".preview pre")).toContainText("cash,100");
  release();
  await expect(page.locator(".preview pre")).not.toContainText("STALE PREVIEW");
});

test("Config retains a conflicting draft and reads back the applied revision", async ({
  page,
}) => {
  await page.goto("config");
  const input = page.getByLabel("Preview limit (bytes)");
  await expect(input).toBeVisible();
  await input.fill("128");
  await page.evaluate(async (base) => {
    const current = await fetch(`${base}/config`);
    const data = await current.json();
    const result = await fetch(`${base}/config`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "If-Match": current.headers.get("ETag")!,
        "Idempotency-Key": crypto.randomUUID(),
      },
      body: JSON.stringify({
        actor: { kind: "commander" },
        target: data.target,
        changes: { preview_byte_cap: 80 },
      }),
    });
    if (!result.ok) throw new Error("Concurrent edit fixture failed");
  }, api);
  await page.getByRole("button", { name: "Review changes" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect(
    page.getByRole("button", { name: "Review changes" }),
  ).toBeFocused();
  await page.getByRole("button", { name: "Review changes" }).click();
  await page.getByRole("button", { name: "Apply", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Config changed since it was read",
  );
  await expect(input).toHaveValue("128");
  await expect(page.getByText("Effective 80", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Review changes" }).click();
  await page.getByRole("button", { name: "Apply", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Configuration applied" }),
  ).toHaveText("Configuration applied and read back.");
  await expect(input).toHaveValue("128");
  await page.reload();
  await expect(page.getByLabel("Preview limit (bytes)")).toHaveValue("128");
});

test("unavailable originals keep metadata and offer download recovery", async ({
  page,
}) => {
  await page.goto("files?name=archive-00001.bin");
  await page
    .getByRole("link", { name: "archive-00001.bin", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "archive-00001.bin", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Download original", exact: true })
    .click();
  await expect(
    page.getByText("The original is unavailable.", { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Retry", exact: true }).last(),
  ).toBeVisible();
});

test("an unavailable content GET keeps the inspector and retries the same download", async ({
  page,
}) => {
  await page.goto(`files/${ledgerHash}?filename=opening-balances.csv`);
  await page.route(
    `${api}/files/${ledgerHash}/content?**`,
    (route) => route.fulfill({ status: 503, json: { message: "Unavailable" } }),
    { times: 1 },
  );
  await page.getByRole("button", { name: "Download original" }).click();
  const error = page
    .getByRole("alert")
    .filter({ hasText: "The original is unavailable." });
  await expect(error).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "opening-balances.csv" }),
  ).toBeVisible();
  const downloading = page.waitForEvent("download");
  await error.getByRole("button", { name: "Retry" }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toBe("opening-balances.csv");
  expect(await readFile((await download.path())!, "utf8")).toBe(ledger);
  await expect(error).toHaveCount(0);
});

test("wrong service and incompatible API preserve a usable connection form", async ({
  page,
}) => {
  await page.route("**/meta", (route) =>
    route.fulfill({
      json: {
        service: "formation",
        api_major: 2,
        deployment: { id: "fixture", label: "Wrong service" },
        node: null,
        public_web_bases: {},
      },
    }),
  );
  await page.goto("files");
  await expect(page.getByRole("alert")).toContainText(
    "expects file_store API 1",
  );
  await expect(page.getByRole("alert")).toContainText("formation API 2");
  await expect(page.getByLabel("API URL")).toHaveValue(api);
});

test("Commander counts and daily instruments open the matching catalog", async ({
  page,
}) => {
  await page.goto("commander");
  await expect(page.locator(".primary-instrument")).toContainText("10,006");
  await page
    .locator(".secondary-instruments a")
    .filter({ hasText: "Available originals" })
    .click();
  await expect(
    page.getByRole("combobox", { name: "Availability", exact: true }),
  ).toHaveValue("available");
  await expect(page.locator("tbody tr")).toHaveCount(6);
  await page.goto("commander");
  await expect(page.locator(".activity-day")).toHaveCount(7);
  await page.locator(".activity-day").last().click();
  await expect(page.locator("tbody tr")).toHaveCount(6);
  expect(new URL(page.url()).searchParams.has("stored_from")).toBeTruthy();
});

test("failed refresh retains the last successful file list", async ({
  page,
}) => {
  await page.goto("files?name=ledger.csv");
  const row = page.getByRole("link", { name: "ledger.csv", exact: true });
  await expect(row).toBeVisible();
  const endpoint = `${api}/files?name=ledger.csv`;
  await page.route(endpoint, (route) => route.abort("failed"));
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Last successful read");
  await expect(row).toBeVisible();
  await page.unroute(endpoint);
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("alert")).not.toBeVisible();
  await expect(row).toBeVisible();
});

test("runtime API configuration works on a first visit", async ({
  browser,
}) => {
  const context = await browser.newContext();
  try {
    const page = await context.newPage();
    await page.route("**/config.js", (route) =>
      route.fulfill({
        contentType: "application/javascript",
        body: `window.WINGMAN_CONFIG={apiBase:${JSON.stringify(api)}};`,
      }),
    );
    await page.goto("http://127.0.0.1:59413/console/files?name=ledger.csv");
    await expect(
      page.getByRole("link", { name: "ledger.csv", exact: true }),
    ).toBeVisible();
    await page.getByRole("link", { name: "Config", exact: true }).click();
    await expect(page.getByLabel("API URL")).toHaveValue(api);
  } finally {
    await context.close();
  }
});

test("Config replays the same command after its committed response is lost", async ({
  page,
  playwright,
}) => {
  await page.goto("config");
  const input = page.getByLabel("Preview limit (bytes)");
  await expect(input).toBeVisible();
  const initial = await page.evaluate(
    async (base) => (await (await fetch(`${base}/config`)).json()).revision,
    api,
  );
  const proxy = await playwright.request.newContext({
    ignoreHTTPSErrors: true,
  });
  const commands: { key: string | undefined; body: string | null }[] = [];
  await page.route(`${api}/config`, async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    commands.push({
      key: route.request().headers()["idempotency-key"],
      body: route.request().postData(),
    });
    if (commands.length === 1) {
      const committed = await proxy.fetch(route.request());
      expect(committed.ok()).toBeTruthy();
      return route.abort("failed");
    }
    return route.continue();
  });
  try {
    await input.fill("144");
    await page.getByRole("button", { name: "Review changes" }).click();
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "Retry update" }),
    ).toBeVisible();
    await expect(input).toBeDisabled();
    await page.getByRole("button", { name: "Retry update" }).click();
    await expect(
      page.getByRole("status").filter({ hasText: "Configuration applied" }),
    ).toBeVisible();
    expect(commands).toHaveLength(2);
    expect(commands[0]).toEqual(commands[1]);
    const resulting = await page.evaluate(
      async (base) => (await (await fetch(`${base}/config`)).json()).revision,
      api,
    );
    expect(resulting).toBe(initial + 1);
  } finally {
    await proxy.dispose();
  }
});

test("empty collections and failed initial reads have distinct states", async ({
  page,
}) => {
  await page.route(`${api}/files*`, async (route) => {
    if (new URL(route.request().url()).pathname.endsWith("/files")) {
      return route.fulfill({
        json: {
          items: [],
          next_cursor: null,
          as_of: new Date().toISOString(),
          snapshot: "019535d9-3df7-79fb-b466-fa907fa17f9e",
        },
      });
    }
    return route.continue();
  });
  await page.goto("files?sort=bytes");
  await expect(
    page.getByText("No stored files.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Clear filters" }),
  ).not.toBeVisible();
  await page.goto("files?name=missing");
  await expect(
    page.getByText("No files match these filters.", { exact: true }),
  ).toBeVisible();
  await page.unroute(`${api}/files*`);
  await page.route(`${api}/files*`, (route) => route.abort("failed"));
  await page.goto("files");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Loading files")).not.toBeVisible();
});

async function tabTo(page: Page, target: Locator) {
  for (let position = 0; position < 60; position++) {
    if (await target.evaluate((element) => document.activeElement === element))
      return;
    await page.keyboard.press("Tab");
  }
  throw new Error("Keyboard navigation did not reach the requested control");
}

test("the file journey works with the keyboard alone", async ({ page }) => {
  await page.goto("files");
  const filename = page.getByLabel("Filename", { exact: true });
  await expect(filename).toBeVisible();
  await tabTo(page, filename);
  await page.keyboard.type("ledger.csv");
  await tabTo(page, page.getByRole("button", { name: "Filter", exact: true }));
  await page.keyboard.press("Enter");
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await tabTo(
    page,
    page.getByRole("link", { name: "ledger.csv", exact: true }),
  );
  await page.keyboard.press("Enter");
  await expect(page.locator(".preview pre")).toContainText("cash,100");
  await tabTo(
    page,
    page.getByRole("button", { name: "Download original", exact: true }),
  );
  const pending = page.waitForEvent("download");
  await page.keyboard.press("Enter");
  const download = await pending;
  expect(await readFile((await download.path())!, "utf8")).toBe(ledger);
});

test("combined filters and both size sort directions survive page boundaries", async ({
  page,
}) => {
  await page.goto("files");
  await page
    .getByLabel("Hash prefix", { exact: true })
    .fill(ledgerHash.slice(0, 16));
  await page.getByLabel("Media type", { exact: true }).fill("text/plain");
  await page
    .getByRole("combobox", { name: "Availability", exact: true })
    .selectOption("available");
  await page
    .getByLabel("Stored from (UTC)", { exact: true })
    .fill(new Date(Date.now() - 172800000).toISOString().slice(0, 10));
  await page
    .getByLabel("Stored before (UTC)", { exact: true })
    .fill(new Date(Date.now() + 172800000).toISOString().slice(0, 10));
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await expect(
    page.getByRole("link", { name: "ledger.csv", exact: true }),
  ).toBeVisible();
  for (const sort of ["bytes", "-bytes"]) {
    await page.goto(`files?sort=${sort}`);
    await expect(page.locator("tbody tr")).toHaveCount(50);
    const firstIDs = await page
      .locator("tbody a")
      .evaluateAll((links) => links.map((link) => link.getAttribute("href")));
    const sizes = (
      await page.locator("tbody td.numeric").allTextContents()
    ).map((value) => Number(value.replaceAll(",", "")));
    const expected = [...sizes].sort((a, b) =>
      sort === "bytes" ? a - b : b - a,
    );
    expect(sizes).toEqual(expected);
    await page.getByRole("button", { name: "Next page" }).click();
    await expect(page.locator("tbody a").first()).not.toHaveAttribute(
      "href",
      firstIDs[0]!,
    );
    await expect(page.locator("tbody tr")).toHaveCount(50);
    const nextIDs = await page
      .locator("tbody a")
      .evaluateAll((links) => links.map((link) => link.getAttribute("href")));
    expect(nextIDs.some((id) => firstIDs.includes(id))).toBeFalsy();
    const nextSize = Number(
      (await page.locator("tbody td.numeric").first().innerText()).replaceAll(
        ",",
        "",
      ),
    );
    if (sort === "bytes")
      expect(nextSize).toBeGreaterThanOrEqual(sizes.at(-1)!);
    else expect(nextSize).toBeLessThanOrEqual(sizes.at(-1)!);
  }
});

test("narrow detail navigation returns to the catalog scroll position", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("files");
  const row = page.getByRole("link", {
    name: "archive-00025.bin",
    exact: true,
  });
  await row.scrollIntoViewIfNeeded();
  const position = await page.evaluate(() => window.scrollY);
  expect(position).toBeGreaterThan(500);
  await row.click();
  await expect(
    page.getByRole("heading", { name: "archive-00025.bin", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Back to files" }).click();
  await expect
    .poll(() => page.evaluate(() => window.scrollY))
    .toBeGreaterThan(position - 5);
});

test("raster and active-content previews preserve their format boundaries", async ({
  page,
}) => {
  await page.goto("config");
  const cap = page.getByLabel("Preview limit (bytes)");
  await expect(cap).toBeVisible();
  if ((await cap.inputValue()) !== "65536") {
    await cap.fill("65536");
    await page.getByRole("button", { name: "Review changes" }).click();
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    await expect(
      page.getByRole("status").filter({ hasText: "Configuration applied" }),
    ).toBeVisible();
  }
  await page.goto("files?name=reference.png");
  await page.getByRole("link", { name: "reference.png", exact: true }).click();
  const raster = page.getByRole("img", { name: "Preview of reference.png" });
  await expect(raster).toBeVisible();
  expect(
    await raster.evaluate(
      (element) => (element as HTMLImageElement).naturalWidth,
    ),
  ).toBe(48);
  await page.goto("files?name=active.html");
  await page.getByRole("link", { name: "active.html", exact: true }).click();
  await expect(
    page.getByText("Preview unavailable for this format.", { exact: true }),
  ).toBeVisible();
  expect(await page.evaluate(() => "executed" in window)).toBeFalsy();
  await expect(
    page.getByRole("button", { name: "Download original", exact: true }),
  ).toBeEnabled();
});

test("returning from detail preserves paging controls", async ({ page }) => {
  await page.goto("files");
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(
    page.getByRole("button", { name: "Previous page" }),
  ).toBeVisible();
  const route = page.url();
  await page.locator("tbody a").first().click();
  await page.getByRole("link", { name: "Back to files" }).click();
  expect(page.url()).toBe(route);
  await expect(
    page.getByRole("button", { name: "Previous page" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Previous page" }).click();
  await expect(
    page.getByRole("link", { name: "ledger.csv", exact: true }),
  ).toBeVisible();
});

test("an expired catalog cursor retries from a fresh first page", async ({
  page,
}) => {
  await page.goto("files");
  await expect(page.locator("tbody tr")).toHaveCount(50);
  await page.route(`${api}/files*`, async (route) => {
    if (new URL(route.request().url()).searchParams.has("cursor")) {
      return route.fulfill({
        status: 410,
        json: {
          code: "cursor_expired",
          message: "Refresh to start a new snapshot",
          fields: [],
          blockers: [],
          retryable: false,
        },
      });
    }
    return route.continue();
  });
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Refresh to start a new snapshot",
  );
  const fresh = page.waitForRequest((request) => {
    const url = new URL(request.url());
    return url.pathname.endsWith("/files") && !url.searchParams.has("cursor");
  });
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await fresh;
  expect(new URL(page.url()).searchParams.has("cursor")).toBeFalsy();
  await expect(
    page.getByRole("link", { name: "ledger.csv", exact: true }),
  ).toBeVisible();
});

test("an expired alias cursor refreshes the original names", async ({
  page,
}) => {
  let reads = 0;
  await page.route(`${api}/files/${ledgerHash}/names*`, (route) => {
    if (new URL(route.request().url()).searchParams.has("cursor"))
      return route.fulfill({
        status: 410,
        json: {
          code: "cursor_expired",
          message: "Refresh original names",
          fields: [],
          blockers: [],
          retryable: false,
        },
      });
    reads++;
    return route.fulfill({
      json: {
        items:
          reads === 1
            ? [{ filename: "ledger.csv" }]
            : [
                { filename: "ledger.csv" },
                { filename: "opening-balances.csv" },
              ],
        next_cursor: reads === 1 ? "expired" : null,
        as_of: new Date().toISOString(),
        snapshot: "019535d9-3df7-79fb-b466-fa907fa17f9e",
      },
    });
  });
  await page.goto(`files/${ledgerHash}`);
  await page.getByRole("button", { name: "More names", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Refresh original names");
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "opening-balances.csv", exact: true }),
  ).toBeVisible();
  expect(reads).toBe(2);
});
