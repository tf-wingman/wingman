// Regenerate the terminal wire fixture from the browser's actual response handlers.
import "./typescript-fixture.mjs";
import { readFileSync, writeFileSync } from "node:fs";
const { fixture, endpoint, uuid } = await import("./formation/fixture.ts");
let handle;
await fixture({
  addInitScript: async () => {},
  route: async (_, callback) => {
    handle = callback;
  },
});
async function get(path) {
  let body;
  await handle({
    request: () => ({ method: () => "GET", url: () => `${endpoint}/${path}` }),
    fulfill: async (response) => {
      if (response.status !== 200)
        throw new Error(`Fixture read failed: ${path}`);
      body = response.json;
    },
  });
  return body;
}
const body = {
  source: "frontend/tests/formation/fixture.ts",
  meta: await get("meta"),
  board: await get("board?limit=25"),
  projects: await get("projects"),
  task: await get(`tasks/${uuid(108)}`),
  history: await get(`tasks/${uuid(108)}/history?sequence=16&limit=50`),
  stopped: await get(`tasks/${uuid(111)}`),
  cancelled: await get(`tasks/${uuid(112)}`),
  reports: await get("reports"),
};
const destination = new URL(
  "../../cli/apps/formation/tests/fixtures/web.json",
  import.meta.url,
);
const serialized = JSON.stringify(body, null, 2) + "\n";
if (process.argv.includes("--check")) {
  if (readFileSync(destination, "utf8") !== serialized)
    throw new Error(
      "Formation CLI fixture differs from the web response handlers; regenerate it.",
    );
} else writeFileSync(destination, serialized);
