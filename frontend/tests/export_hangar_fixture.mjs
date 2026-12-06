import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { nodes, instances, endpoint } from "./hangar/fixture.ts";
import { group, harness } from "./hangar/catalog-fixture.ts";
import { configView } from "./hangar/config-fixture.ts";
import { commander } from "./hangar/commander-fixture.ts";

const destination = resolve(
  import.meta.dirname,
  "../../cli/apps/hangar/tests/fixtures/directory.json",
);
const page = (items) => ({
  items,
  next_cursor: null,
  snapshot: "019b2a9e-c600-7000-8000-000000000900",
  as_of: nodes[0].observed_at,
});
const fixture = {
  source: "frontend/tests/hangar/fixture.ts",
  endpoint,
  meta: {
    service: "hangar",
    api_major: 1,
    server_time: nodes[0].observed_at,
    capabilities: [],
    deployment: {
      id: "019b2a9e-c600-7000-8000-000000000300",
      label: "Test fleet",
    },
    node: { id: nodes[0].id, label: "owner@atlantis" },
    public_web_bases: { hangar: null, formation: null, file_store: null },
  },
  nodes: {
    ...page(nodes.slice(0, 4)),
    membership_revision: 1,
    membership_etag: '"membership-1"',
  },
  instances: page(instances),
  commander,
  configs: nodes
    .slice(0, 2)
    .map((node) => configView(node.id, { revision: 1, heartbeat: 10 })),
  groups: page([group]),
  harnesses: page([harness]),
  templates: page([
    {
      id: group.compatible_template_ids[0],
      name: "Backend Developer",
      compatible_groups: [{ id: group.id, label: group.name }],
    },
  ]),
};
const output = JSON.stringify(fixture, null, 2) + "\n";
if (process.argv.includes("--check")) {
  if (readFileSync(destination, "utf8") !== output)
    throw new Error(
      "Regenerate Hangar's shared terminal fixture with node tests/export_hangar_fixture.mjs",
    );
} else {
  mkdirSync(dirname(destination), { recursive: true });
  writeFileSync(destination, output);
}
