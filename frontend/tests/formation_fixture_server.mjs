// A real HTTPS endpoint backed by the same handlers used for browser acceptance.
import "./typescript-fixture.mjs";
import { createServer } from "node:https";
import { readFileSync, appendFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { parseArgs } from "node:util";

const { values } = parseArgs({
  options: {
    certificate: { type: "string" },
    key: { type: "string" },
    requests: { type: "string" },
  },
});
const { endpoint, statuses } = await import("./formation/fixture.ts");
const { operatorFixture } = await import("./formation/operator-fixture.ts");
const routes = [];
const state = await operatorFixture({
  addInitScript: async () => {},
  route: async (pattern, handle) => {
    routes.push({ pattern, handle });
  },
});
let delay = 0;
let service = "formation";
let major = 1;
let failHistory = false;
const prefix = "/formation-api/api/v1";
const server = createServer(
  { cert: readFileSync(values.certificate), key: readFileSync(values.key) },
  async (request, response) => {
    try {
      const url = new URL(request.url, "https://fixture.test");
      if (!url.pathname.startsWith(prefix + "/")) {
        response.writeHead(404).end();
        return;
      }
      const relative = request.url.slice(prefix.length);
      if (failHistory && relative.includes("/history?")) {
        appendFileSync(
          values.requests,
          JSON.stringify({
            method: request.method,
            path: request.url,
            status: 503,
          }) + "\n",
        );
        response.writeHead(503, { "Content-Type": "application/json" }).end(
          JSON.stringify({
            code: "unavailable",
            message: "History temporarily unavailable",
          }),
        );
        return;
      }
      const canonical = endpoint + relative;
      const route = routes.findLast(({ pattern }) =>
        pattern.endsWith("**")
          ? canonical.startsWith(pattern.slice(0, -2))
          : canonical === pattern,
      );
      if (!route) throw new Error("No fixture handler: " + relative);
      const chunks = [];
      for await (const chunk of request) chunks.push(chunk);
      const body = Buffer.concat(chunks).toString();
      const delayed = ["/board", "/projects", "/reports", "/commander"].some(
        (path) => relative.startsWith(path),
      )
        ? delay
        : 0;
      await route.handle({
        request: () => ({
          method: () => request.method,
          url: () => canonical,
          headers: () => request.headers,
          postDataJSON: () => JSON.parse(body),
        }),
        abort: () => {
          appendFileSync(
            values.requests,
            JSON.stringify({
              method: request.method,
              path: request.url,
              status: "aborted",
              key: request.headers["idempotency-key"],
              etag: request.headers["if-match"],
              request_body: body ? JSON.parse(body) : undefined,
            }) + "\n",
          );
          response.destroy();
        },
        fulfill: async (value) => {
          const data = value.json;
          if (relative === "/meta") {
            data.service = service;
            data.api_major = major;
          }
          appendFileSync(
            values.requests,
            JSON.stringify({
              method: request.method,
              path: request.url,
              status: value.status || 200,
              key: request.headers["idempotency-key"],
              etag: request.headers["if-match"],
              request_body: body ? JSON.parse(body) : undefined,
              revision: data.revision,
              snapshot: data.snapshot,
              cohort_size: data.cohort_size,
              median_elapsed: data.median_elapsed,
              daily: data.daily,
              metrics: data.metrics,
              task_ids: data.lanes?.flatMap((lane) =>
                lane.items.map((row) => row.id),
              ),
            }) + "\n",
          );
          if (delayed)
            await new Promise((resolve) => setTimeout(resolve, delayed));
          if (!response.destroyed)
            response
              .writeHead(value.status || 200, {
                "Content-Type": "application/json",
                ...value.headers,
              })
              .end(JSON.stringify(data));
        },
      });
    } catch (error) {
      appendFileSync(
        values.requests,
        JSON.stringify({
          method: request.method,
          path: request.url,
          status: 500,
          error: String(error),
        }) + "\n",
      );
      if (!response.destroyed && !response.headersSent)
        response
          .writeHead(500, { "Content-Type": "application/json" })
          .end(
            JSON.stringify({ code: "fixture_error", message: String(error) }),
          );
    }
  },
);
createInterface({ input: process.stdin }).on("line", (line) => {
  try {
    const command = JSON.parse(line);
    if (command.delay_ms !== undefined) delay = command.delay_ms;
    if (command.service !== undefined) service = command.service;
    if (command.major !== undefined) major = command.major;
    for (const [input, field] of [
      ["conflict", "conflict"],
      ["lost", "lost"],
      ["pending_once", "pendingOnce"],
      ["stale_read", "staleRead"],
      ["wrong_read", "wrongRead"],
      ["wrong_ack", "wrongAck"],
      ["missing_tag", "missingTag"],
      ["wrong_value", "wrongValue"],
      ["read_failure", "readFailure"],
      ["supersede", "supersede"],
    ])
      if (command[input] !== undefined) state[field] = command[input];
    if (command.fail_board !== undefined) state.failBoard = command.fail_board;
    if (command.fail_report !== undefined)
      state.failReport = command.fail_report;
    if (command.fail_history !== undefined) failHistory = command.fail_history;
    if (command.append_entry) {
      const { task_id, ...entry } = command.append_entry;
      const row = state.records.find((row) => row.card.id === task_id);
      const history = state.histories.get(task_id);
      if (!row || !history || entry.sequence !== row.detail.sequence + 1)
        throw new Error("Append must identify the next Task history entry");
      history.push(entry);
      row.detail.sequence = entry.sequence;
    }
    if (command.move_task) {
      const row = state.records.find(
        (row) => row.card.id === command.move_task,
      );
      row.card.status = "in_progress";
      row.card.active_role = "assignee";
      row.card.active_agent = row.detail.roles.assignee.agent;
    }
    if (command.expire)
      for (const snapshot of state.snapshots.keys())
        state.expiredSnapshots.add(snapshot);
    if (command.literal_title)
      state.records[0].card.title = command.literal_title;
    process.stdout.write(JSON.stringify({ controlled: true }) + "\n");
  } catch (error) {
    process.stdout.write(JSON.stringify({ error: String(error) }) + "\n");
  }
});
server.listen(0, "127.0.0.1", () =>
  process.stdout.write(
    JSON.stringify({
      base: `https://127.0.0.1:${server.address().port}${prefix}`,
      statuses,
    }) + "\n",
  ),
);
process.on("SIGTERM", () => server.close(() => process.exit(0)));
