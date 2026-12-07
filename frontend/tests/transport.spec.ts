import { test, expect } from "@playwright/test";

for (const allow of [false, true]) {
  test(`HTTP API requires runtime opt-in: ${allow}`, async ({ page }) => {
    const api = "http://127.0.0.1:59999/api/v1";
    const requests: string[] = [];
    await page.route("**/config.js", (route) =>
      route.fulfill({
        contentType: "application/javascript",
        body: `window.WINGMAN_CONFIG=${JSON.stringify({ apiBase: api, allowInsecureHttp: allow })};`,
      }),
    );
    await page.route(`${api}/**`, (route) => {
      const path = new URL(route.request().url()).pathname;
      requests.push(path);
      return route.fulfill({
        json: path.endsWith("/meta")
          ? {
              service: "file_store",
              api_major: 1,
              deployment: {
                id: "019535d9-3df7-79fb-b466-fa907fa17f9e",
                label: "HTTP File Store",
              },
              public_web_bases: {},
              node: null,
            }
          : {
              items: [],
              next_cursor: null,
              as_of: new Date().toISOString(),
              snapshot: "http-test",
            },
      });
    });
    await page.goto("");
    if (allow) {
      await expect(
        page.getByText("HTTP File Store", { exact: true }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: "Files", exact: true }),
      ).toBeVisible();
      await expect
        .poll(() => requests.some((path) => path.startsWith("/api/v1/files")))
        .toBe(true);
    } else {
      await expect(page.getByRole("alert")).toContainText(
        "Enter an HTTPS API URL",
      );
      expect(requests).toEqual([]);
    }
  });
}
