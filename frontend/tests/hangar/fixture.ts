import type { Page } from "@playwright/test";
import type { InstanceRecord, NodeRecord } from "../../apps/hangar/src/models";

export const endpoint = "https://hangar.test/fleet/api/v1";
export const themes = [
  "material-light",
  "material-dark",
  "monokai-light",
  "monokai-dark",
  "solarized-light",
  "solarized-dark",
];
export async function initialTheme(page: Page, theme: string) {
  await page.addInitScript(
    (value) => localStorage.setItem("wingman-hangar-theme", value),
    theme,
  );
}
export const offlineId = "019b2a9e-c600-7000-8000-000000000003";
export const groupId = "019b2a9e-c600-7000-8000-000000000201";
export const templateId = "019b2a9e-c600-7000-8000-000000000202";
const observed = "2026-12-06T03:00:00Z";
function uuid(index: number) {
  return `019b2a9e-c600-7000-8000-${String(index).padStart(12, "0")}`;
}

export const nodes: NodeRecord[] = Array.from({ length: 60 }, (_, index) => ({
  id: uuid(index + 1),
  ssh: {
    user: "owner",
    host:
      index === 0
        ? "atlantis"
        : index === 1
          ? "endeavour"
          : index === 2
            ? "endurance"
            : `secondary-${index}`,
    port: 22,
  },
  role: index === 0 ? "main" : "secondary",
  https_base: `${endpoint}/node-${index}`,
  reachability:
    index === 2
      ? "offline"
      : index === 3
        ? "stale"
        : index > 3
          ? "never_seen"
          : "reachable",
  observed_at: index > 3 ? null : observed,
  instance_count: index === 2 ? 1 : 0,
  membership_revision: 1,
  revision: 1,
  retired_at: null,
  coordinator: null,
  blockers: [],
}));

const common = {
  node: { id: offlineId, label: "owner@endurance" },
  group: { id: groupId, label: "Drone" },
  template: { id: templateId, label: "Backend Developer" },
  harness: { id: uuid(203), label: "Backend profile" },
  base_group: "drone",
  bound_revisions: { group: 1, template: 2, harness: 3 },
  workspace: "/workspace/ledger",
  project_id: null,
  connector: "opencode",
  model: "openai/gpt-6.1-sol",
  effort: "medium",
  revision: 1,
  observed_at: observed,
  reachability: "offline" as const,
  conversation_id: uuid(204),
};
export const instances: InstanceRecord[] = [
  {
    ...common,
    id: uuid(101),
    label: "Idle worker",
    thread_ref: "native-idle-thread",
    status: "idle",
    ended_at: null,
    end_reason: null,
  },
  {
    ...common,
    id: uuid(102),
    label: "Ended reviewer",
    conversation_id: uuid(205),
    thread_ref: "native-ended-thread",
    status: "ended",
    ended_at: observed,
    end_reason: "thread_lost",
  },
];

export async function fixture(page: Page) {
  await page.addInitScript(
    (value) => localStorage.setItem("wingman-hangar-endpoint", value),
    endpoint,
  );
  const methods: string[] = [];
  await page.route(`${endpoint}/**`, async (route) => {
    methods.push(route.request().method());
    const url = new URL(route.request().url());
    const path = url.pathname.replace("/fleet/api/v1/", "");
    const paged = (items: unknown[], next: string | null = null) => ({
      items,
      next_cursor: next,
      snapshot: uuid(900),
      as_of: observed,
    });
    let body: unknown;
    if (path === "meta")
      body = {
        service: "hangar",
        api_major: 1,
        deployment: { id: uuid(300), label: "Test fleet" },
        node: { id: nodes[0].id, label: "owner@atlantis" },
        public_web_bases: { hangar: null, formation: null, file_store: null },
      };
    else if (path === "nodes") {
      const offset = url.searchParams.get("cursor") ? 50 : 0;
      const limit = Number(url.searchParams.get("limit") || 50);
      body = {
        ...paged(
          nodes.slice(offset, offset + limit),
          offset + limit < nodes.length ? "after-50" : null,
        ),
        membership_revision: 1,
        membership_etag: '"membership-1"',
      };
    } else if (path.startsWith("nodes/"))
      body = nodes.find((node) => node.id === path.split("/")[1]);
    else if (path === "instances")
      body = paged(
        instances.filter((agent) =>
          [
            !url.searchParams.get("node_id") ||
              url.searchParams.get("node_id") === agent.node.id,
            !url.searchParams.get("group_id") ||
              url.searchParams.get("group_id") === agent.group.id,
            !url.searchParams.get("template_id") ||
              url.searchParams.get("template_id") === agent.template.id,
            !url.searchParams.get("status") ||
              url.searchParams.get("status") === agent.status,
          ].every(Boolean),
        ),
      );
    else if (path.startsWith("instances/"))
      body = instances.find((agent) => agent.id === path.split("/")[1]);
    else if (path === "groups") body = paged([{ id: groupId, name: "Drone" }]);
    else if (path === "templates")
      body = paged([{ id: templateId, name: "Backend Developer" }]);
    else if (path === "config")
      body = {
        target: { service: "hangar", id: nodes[0].id },
        revision: 1,
        observed_at: observed,
        settings: [],
        drift: null,
      };
    await route.fulfill({
      status: body ? 200 : 404,
      contentType: "application/json",
      headers: { "Access-Control-Allow-Origin": "*", ETag: '"1"' },
      body: JSON.stringify(
        body || {
          code: "unknown_record",
          message: "Record unavailable",
          fields: [],
          blockers: [],
          retryable: false,
        },
      ),
    });
  });
  return methods;
}
