import { expect, type Page } from "@playwright/test";
import {
  endpoint,
  fixture,
  matches,
  observed,
  statuses,
  uuid,
} from "./fixture";
import { report } from "./report-fixture";

export function configView(revision: number, concurrency: number) {
  return {
    target: { service: "formation", id: uuid(50) },
    revision,
    observed_at: observed,
    drift: null,
    settings: [
      {
        key: "dispatch_concurrency",
        label: "Dispatch concurrency",
        type: "integer",
        unit: "turns",
        min: 1,
        max: 256,
        choices: null,
        default: 8,
        effective: concurrency,
        pending: null,
        mutable: true,
        restart_required: false,
      },
      {
        key: "database",
        label: "Database connection",
        type: "secret",
        mutable: false,
        configured: true,
        restart_required: true,
      },
    ],
  };
}

export async function operatorFixture(page: Page) {
  const base = await fixture(page);
  const state = Object.assign(base, {
    revision: 1,
    concurrency: 8,
    previous: 8,
    conflict: false,
    lost: false,
    pendingOnce: false,
    staleRead: false,
    wrongRead: false,
    missingTag: false,
    wrongValue: false,
    readFailure: false,
    wrongAck: false,
    supersede: false,
    writes: [] as {
      key: string;
      etag: string;
      body: {
        actor: { kind: string };
        target: { service: string; id: string };
        changes: { dispatch_concurrency: number };
      };
    }[],
    applied: 0,
    receipts: new Map<string, { signature: string; body: object }>(),
  });
  await page.route(`${endpoint}/config`, async (route) => {
    const request = route.request();
    state.methods.push(request.method());
    state.requests.push(request.url());
    if (request.method() === "GET") {
      if (state.readFailure)
        return route.fulfill({
          status: 503,
          json: {
            code: "unavailable",
            message: "Config readback temporarily unavailable",
          },
        });
      if (state.supersede && state.applied) {
        state.supersede = false;
        state.revision++;
        state.concurrency = 9;
      }
      const value = configView(
        state.staleRead && state.applied ? state.revision - 1 : state.revision,
        (state.staleRead || state.wrongValue) && state.applied
          ? state.previous
          : state.concurrency,
      );
      if (state.wrongRead) value.target.id = uuid(999);
      return route.fulfill({
        json: value,
        headers: {
          ...(state.missingTag ? {} : { ETag: `"config-${value.revision}"` }),
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Expose-Headers": "ETag",
        },
      });
    }
    expect(request.method()).toBe("PATCH");
    const command = {
      key: request.headers()["idempotency-key"],
      etag: request.headers()["if-match"],
      body: request.postDataJSON(),
    };
    state.writes.push(command);
    expect(command.body.actor).toEqual({ kind: "commander" });
    expect(command.body.target).toEqual({ service: "formation", id: uuid(50) });
    const signature = JSON.stringify({
      etag: command.etag,
      body: command.body,
    });
    if (state.receipts.has(command.key)) {
      const receipt = state.receipts.get(command.key)!;
      expect(receipt.signature).toBe(signature);
      return route.fulfill({ json: receipt.body });
    }
    if (state.conflict) {
      state.conflict = false;
      state.revision++;
      state.concurrency = 10;
    }
    if (command.etag !== `"config-${state.revision}"`)
      return route.fulfill({
        status: 412,
        json: {
          code: "revision_conflict",
          message: "Config changed since it was read",
          current_revision: state.revision,
        },
      });
    const next = command.body.changes.dispatch_concurrency;
    if (!Number.isInteger(next) || next < 1 || next > 256)
      return route.fulfill({
        status: 422,
        json: {
          code: "invalid_fields",
          message: "Choose 1 to 256 concurrent turns",
          fields: [
            {
              path: "changes.dispatch_concurrency",
              reason: "Must be an integer from 1 to 256",
            },
          ],
        },
      });
    state.previous = state.concurrency;
    state.concurrency = next;
    state.revision++;
    state.applied++;
    const result = {
      target: command.body.target,
      revision: state.revision,
      observed_at: observed,
      results: [
        {
          key: "dispatch_concurrency",
          state: "applied",
          effective: next,
          pending: null,
        },
      ],
    };
    state.receipts.set(command.key, {
      signature,
      body: structuredClone(result),
    });
    if (state.lost) {
      state.lost = false;
      return route.abort("connectionreset");
    }
    if (state.pendingOnce) {
      state.pendingOnce = false;
      return route.fulfill({
        status: 202,
        json: {
          target: result.target,
          revision: result.revision,
          state: "pending",
          operation_id: uuid(700),
        },
      });
    }
    if (state.wrongAck) {
      state.wrongAck = false;
      result.target = { service: "formation", id: uuid(999) };
    }
    return route.fulfill({ json: result });
  });
  await page.route(`${endpoint}/commander**`, async (route) => {
    state.methods.push(route.request().method());
    state.requests.push(route.request().url());
    const snapshot =
      new URL(route.request().url()).searchParams.get("snapshot") ||
      uuid(state.sequence++);
    if (!state.snapshots.has(snapshot))
      state.snapshots.set(snapshot, structuredClone(state.records));
    const rows = state.snapshots.get(snapshot)!;
    const summary = report(
      rows,
      snapshot,
      observed,
      new URLSearchParams(),
      statuses,
      matches,
    );
    const metric = (
      code: string,
      value: number,
      route: string,
      query: object,
    ) => ({
      code,
      value,
      unit: code === "project_count" ? "projects" : "tasks",
      state: "measured",
      observed_at: observed,
      window_start: null,
      window_end: null,
      reporting_count: null,
      eligible_count: null,
      drill_down: { route, query },
    });
    await route.fulfill({
      json: {
        commander: { label: "Commander" },
        deployment: { id: uuid(50), label: "Formation test" },
        as_of: observed,
        metrics: [
          metric("project_count", 2, "/projects", {}),
          metric(
            "working_task_count",
            rows.filter((row) =>
              ["in_progress", "testing", "fixing"].includes(row.card.status),
            ).length,
            "/reports",
            { snapshot },
          ),
          metric("done_7d", summary.cohort_size, "/board", {
            snapshot,
            done_from: summary.from_date + "T00:00:00Z",
            done_until: summary.until_date + "T00:00:00Z",
          }),
        ],
        daily: summary.daily.map((day) => ({
          date: day.date,
          metrics: [
            metric("done_count", day.done_count, "/board", day.drill_down),
          ],
        })),
      },
    });
  });
  return state;
}
