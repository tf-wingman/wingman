import type { Page } from "@playwright/test";
import type {
  Assignment,
  Board,
  LaneCode,
  Project,
  Role,
  Status,
  Task,
  TaskCard,
} from "../../apps/formation/src/models";
import { seedHistory } from "./history-fixture";
import { report } from "./report-fixture";

export const endpoint = "https://formation.test/control/api/v1";
export const observed = "2026-12-07T03:00:00Z";
export function uuid(index: number) {
  return `019b2a9e-c600-7000-8000-${String(index).padStart(12, "0")}`;
}
export const projects: Project[] = [
  {
    id: uuid(1),
    name: "Ledger audit",
    workspace: "/workspace/ledger",
    project_manager: { id: uuid(11), label: "Ledger manager" },
    task_count: 0,
    resources: [
      {
        kind: "artifact",
        label: "Audit artifacts",
        reference: "/workspace/artifacts",
      },
    ],
    library_id: uuid(21),
  },
  {
    id: uuid(2),
    name: "Product launch",
    workspace: "/workspace/launch",
    project_manager: { id: uuid(12), label: "Launch manager" },
    task_count: 0,
    resources: [],
    library_id: uuid(22),
  },
];
export const statuses: Status[] = [
  "created",
  "in_progress",
  "submitted",
  "testing",
  "findings_submitted",
  "fixing",
  "fix_submitted",
  "paused",
  "done",
  "failed",
  "blocked",
  "stopped_by_user",
  "cancelled",
];
export const lanes: [LaneCode, string, Status[]][] = [
  ["queue", "Queue", ["created"]],
  ["work", "Work", ["in_progress"]],
  ["review", "Review", ["submitted", "testing"]],
  ["rework", "Rework", ["findings_submitted", "fixing", "fix_submitted"]],
  ["on_hold", "On hold", ["paused", "stopped_by_user"]],
  ["closed", "Closed", ["done", "failed", "blocked", "cancelled"]],
];
export const nodes = [
  { id: uuid(31), label: "owner@atlantis" },
  { id: uuid(32), label: "owner@endurance (retired)" },
];
function filterIdentity(query: URLSearchParams) {
  const normalized = new URLSearchParams(query);
  normalized.sort();
  return normalized.toString();
}
export type Record = {
  card: TaskCard;
  detail: Task;
  created_at: string;
  first_done_at: string | null;
  assignments: {
    role: Role;
    agent: Assignment["agent"];
    node: Assignment["node"];
  }[];
};
export function records(): Record[] {
  return [
    ...statuses,
    ...Array<Status>(55).fill("created"),
    "done" as const,
  ].map((status, index) => {
    const project = projects[index === 9 ? 1 : 0];
    const same = index === 3;
    const assignee: Assignment = {
      agent: { id: uuid(1000 + index * 10), label: `Worker ${index + 1}` },
      node: index === 12 ? null : nodes[0],
    };
    const tester: Assignment = same
      ? assignee
      : {
          agent: {
            id: uuid(1001 + index * 10),
            label: `Tester ${index + 1}`,
          },
          node: nodes[1],
        };
    const roles = {
      creator: { agent: project.project_manager, node: nodes[0] },
      assignee,
      tester,
      fixer: tester,
    };
    const active =
      status === "in_progress"
        ? "assignee"
        : status === "testing"
          ? "tester"
          : status === "fixing"
            ? "fixer"
            : null;
    const title =
      index < statuses.length
        ? `${status.replaceAll("_", " ")} · audit ledger`
        : status === "done"
          ? "Completed tax review"
          : `Queued audit ${String(index).padStart(3, "0")}`;
    const card: TaskCard = {
      id: uuid(100 + index),
      title,
      project: { id: project.id, label: project.name },
      status,
      active_role: active,
      active_agent: active ? roles[active].agent : null,
      prior_phase: ["paused", "stopped_by_user"].includes(status)
        ? "fixing"
        : null,
      last_change_at: observed,
    };
    return {
      card,
      created_at: observed,
      first_done_at: null,
      assignments: Object.entries(roles).map(([role, value]) => ({
        role: role as Role,
        ...value,
      })),
      detail: {
        id: card.id,
        project: card.project,
        sequence: 1,
        original_payload: {
          title,
          description:
            "Review the ledger, keep exact evidence, and report the result.",
          attachments: [],
        },
        effective_payload: {
          title,
          description:
            "Review the ledger, keep exact evidence, and report the result.",
          attachments: [],
        },
        roles,
        status,
        active_role: active,
        prior_phase: card.prior_phase,
        pause: null,
        stop: null,
        related_task_ids: [],
        successor_id: null,
        dispatch_state: active ? "started" : null,
      },
    };
  });
}

export function matches(row: Record, query: URLSearchParams) {
  for (const [key, lower] of [
    ["done_from", true],
    ["done_until", false],
  ] as const) {
    if (
      query.has(key) &&
      (!row.first_done_at ||
        (lower
          ? Date.parse(row.first_done_at) < Date.parse(query.get(key)!)
          : Date.parse(row.first_done_at) >= Date.parse(query.get(key)!)))
    )
      return false;
  }
  if (
    query.get("project_id") &&
    row.card.project.id !== query.get("project_id")
  )
    return false;
  if (query.get("status") && row.card.status !== query.get("status"))
    return false;
  if (
    query.get("lane") &&
    !lanes
      .find((lane) => lane[0] === query.get("lane"))?.[2]
      .includes(row.card.status)
  )
    return false;
  if (
    query.get("updated_from") &&
    Date.parse(row.card.last_change_at) < Date.parse(query.get("updated_from")!)
  )
    return false;
  if (
    query.get("updated_until") &&
    Date.parse(row.card.last_change_at) >=
      Date.parse(query.get("updated_until")!)
  )
    return false;
  return (
    !["participant_id", "role", "node_id"].some((key) => query.has(key)) ||
    row.assignments.some(
      (value) =>
        (!query.get("participant_id") ||
          value.agent.id === query.get("participant_id")) &&
        (!query.get("role") || value.role === query.get("role")) &&
        (!query.get("node_id") || value.node?.id === query.get("node_id")),
    )
  );
}

export async function fixture(page: Page) {
  await page.addInitScript(
    (value) => localStorage.setItem("wingman-formation-endpoint", value),
    endpoint,
  );
  const state = {
    records: records(),
    methods: [] as string[],
    requests: [] as string[],
    failBoard: false,
    failReport: false,
    expiredSnapshots: new Set<string>(),
    snapshots: new Map<string, Record[]>(),
    sequence: 900,
  };
  const histories = new Map(
    state.records.map((row, index) => [
      row.card.id,
      seedHistory(row.detail, index, uuid, observed),
    ]),
  );
  for (const row of state.records) {
    const entries = histories.get(row.card.id)!;
    row.created_at = entries[0].at;
    row.first_done_at =
      entries.find((entry) => entry.kind === "done")?.at || null;
  }
  state.records[12].detail.successor_id = state.records[13].card.id;
  state.records[13].detail.related_task_ids = [state.records[12].card.id];
  const cursors = new Map<
    string,
    { snapshot: string; offset: number; filter: string }
  >();
  function take<T>(
    rows: T[],
    limit: number,
    offset: number,
    snapshot: string,
    query: URLSearchParams,
    scope: string,
  ) {
    let next: string | null = null;
    if (offset + limit < rows.length) {
      next = `opaque ${scope} ${state.sequence++}`;
      cursors.set(next, {
        snapshot,
        offset: offset + limit,
        filter: filterIdentity(query),
      });
    }
    return {
      items: rows.slice(offset, offset + limit),
      next_cursor: next,
      as_of: observed,
      snapshot,
    };
  }
  await page.route(`${endpoint}/**`, async (route) => {
    const request = route.request();
    state.methods.push(request.method());
    state.requests.push(request.url());
    const url = new URL(request.url());
    const path = url.pathname.replace("/control/api/v1/", "");
    const query = url.searchParams;
    const requestedSnapshot =
      query.get("snapshot") || cursors.get(query.get("cursor") || "")?.snapshot;
    const expired =
      requestedSnapshot && state.expiredSnapshots.has(requestedSnapshot);
    let body: unknown,
      status = 200;
    if (request.method() !== "GET") {
      status = 405;
      body = {
        code: "browse_only",
        message: "This fixture only accepts reads",
      };
    } else if (path === "meta")
      body = {
        service: "formation",
        api_major: 1,
        server_time: observed,
        capabilities: [],
        deployment: { id: uuid(50), label: "Formation test" },
        node: null,
        cluster: null,
        public_web_bases: { hangar: null, file_store: null, formation: null },
      };
    else if (path === "reports") {
      if (state.failReport) {
        status = 503;
        body = {
          code: "unavailable",
          message: "Reports temporarily unavailable",
        };
      } else if (expired) {
        status = 410;
        body = { code: "expired_snapshot", message: "Task snapshot expired" };
      } else {
        const snapshot = query.get("snapshot") || uuid(state.sequence++);
        if (!state.snapshots.has(snapshot))
          state.snapshots.set(snapshot, structuredClone(state.records));
        try {
          body = report(
            state.snapshots.get(snapshot)!,
            snapshot,
            observed,
            query,
            statuses,
            matches,
          );
        } catch (error) {
          status = 422;
          body = { code: "invalid_date_range", message: String(error) };
        }
      }
    } else if (path === "projects") {
      const selected = projects
        .filter((row) =>
          row.name.toLowerCase().includes((query.get("q") || "").toLowerCase()),
        )
        .map((row) => ({
          ...row,
          task_count: state.records.filter(
            (task) => task.card.project.id === row.id,
          ).length,
        }));
      body = {
        items: selected,
        next_cursor: null,
        as_of: observed,
        snapshot: uuid(55),
      };
    } else if (path.startsWith("projects/")) {
      const project = projects.find((row) => row.id === path.split("/")[1]);
      body = project && {
        ...project,
        task_count: state.records.filter(
          (row) => row.card.project.id === project.id,
        ).length,
      };
    } else if (path === "board" || path === "tasks") {
      if (state.failBoard && path === "board") {
        status = 503;
        body = {
          code: "unavailable",
          message: "Board temporarily unavailable",
        };
      } else if (expired) {
        status = 410;
        body = { code: "expired_snapshot", message: "Task snapshot expired" };
      } else {
        const cursor = query.get("cursor")
          ? cursors.get(query.get("cursor")!)
          : null;
        const snapshot =
          query.get("snapshot") || cursor?.snapshot || uuid(state.sequence++);
        if (!state.snapshots.has(snapshot))
          state.snapshots.set(snapshot, structuredClone(state.records));
        const rows = state.snapshots.get(snapshot)!;
        const filters = new URLSearchParams(query);
        for (const key of ["snapshot", "cursor", "limit", "selected_task_id"])
          filters.delete(key);
        const limit = Number(query.get("limit") || 50);
        if (limit > 100) throw new Error("Unbounded client page");
        if (
          cursor &&
          (cursor.filter !== filterIdentity(filters) ||
            cursor.snapshot !== snapshot)
        )
          throw new Error("Cursor used with a different snapshot or filter");
        if (path === "tasks")
          body = take(
            rows.filter((row) => matches(row, filters)).map((row) => row.card),
            limit,
            cursor?.offset || 0,
            snapshot,
            filters,
            "tasks",
          );
        else {
          const participants = [
            ...new Map(
              rows.flatMap((row) =>
                row.assignments.map(
                  (value) => [value.agent.id, value.agent] as const,
                ),
              ),
            ).values(),
          ];
          let selectedPage: { lane: string; cursor: string | null } | null =
            null;
          const value: Board = {
            as_of: observed,
            snapshot,
            filter_choices: {
              projects: projects.map((row) => ({
                id: row.id,
                label: row.name,
              })),
              participants,
              nodes,
              roles: ["creator", "assignee", "tester", "fixer"].map((code) => ({
                code,
                label: code,
              })),
              statuses: statuses.map((code) => ({
                code,
                label: code.replaceAll("_", " "),
              })),
            },
            lanes: lanes.map(([code, label, states]) => {
              const selected = rows
                .filter(
                  (row) =>
                    matches(row, filters) && states.includes(row.card.status),
                )
                .map((row) => row.card);
              const params = new URLSearchParams(filters);
              params.set("lane", code);
              const index = selected.findIndex(
                (row) => row.id === query.get("selected_task_id"),
              );
              if (index >= 0) {
                const offset = index - (index % limit);
                const cursor = offset ? `selected ${state.sequence++}` : null;
                if (cursor)
                  cursors.set(cursor, {
                    snapshot,
                    offset,
                    filter: filterIdentity(params),
                  });
                selectedPage = { lane: code, cursor };
              }
              return {
                code,
                label,
                total: selected.length,
                ...take(selected, limit, 0, snapshot, params, code),
              };
            }),
          };
          body = { ...value, selected_page: selectedPage };
        }
      }
    } else if (path.startsWith("tasks/")) {
      const id = path.split("/")[1];
      const row = state.records.find((value) => value.card.id === id);
      const sequence = Number(query.get("sequence") || row?.detail.sequence);
      const entries =
        histories.get(id)?.filter((entry) => entry.sequence <= sequence) || [];
      if (path.endsWith("/history")) {
        const cursor = query.get("cursor")
          ? cursors.get(query.get("cursor")!)
          : null;
        const filter = new URLSearchParams({
          task_history: id,
          sequence: String(sequence),
        });
        if (cursor && cursor.filter !== filterIdentity(filter))
          throw new Error("History cursor belongs to another Task or revision");
        body = take(
          entries,
          Number(query.get("limit") || 50),
          cursor?.offset || 0,
          cursor?.snapshot || uuid(state.sequence++),
          filter,
          "history",
        );
      } else if (row) {
        body = structuredClone(row.detail);
        if (query.has("sequence")) {
          const detail = body as Task;
          detail.sequence = sequence;
          detail.status = entries.at(-1)!.to_status;
          detail.effective_payload = structuredClone(detail.original_payload);
          for (const entry of entries)
            if (entry.amendment)
              Object.assign(detail.effective_payload, entry.amendment);
          if (!entries.some((entry) => entry.kind === "stopped"))
            detail.stop = null;
          else if (
            detail.stop &&
            Date.parse(detail.stop.stopped_at!) > Date.parse(entries.at(-1)!.at)
          ) {
            detail.stop.state = "pending";
            detail.stop.stopped_at = null;
          }
          if (detail.status !== "cancelled") detail.successor_id = null;
        }
      }
    } else {
      status = 404;
      body = {
        code: "unknown_path",
        message: "Unexpected fixture path: " + path,
      };
    }
    if (body === undefined) {
      status = 404;
      body = { code: "unknown_record", message: "Record unavailable" };
    }
    await route.fulfill({ status, json: body });
  });
  return Object.assign(state, { histories });
}
