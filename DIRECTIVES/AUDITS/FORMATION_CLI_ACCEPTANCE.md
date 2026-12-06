# Formation CLI acceptance

Stage 10 terminal work is in progress, 2026-12-07. Formation web passed its
preceding checkpoint, including a browser on Buran. This record follows
`DIRECTIVES/PLANS/FORMATION_CLI.md` and does not close that plan or the full goal.

| Plan item | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Board and Projects | Typed Project, board and lane records consume the web response fixture. All thirteen statuses retain their exact labels in six lanes. The board controller cancels superseded reads, rejects an old project/endpoint reply, retains selection and timestamp on page failure, rejects a mismatched snapshot and preserves a selected Task when it moves lanes. Pages request at most twenty-five cards; each lane retains one current page and at most sixty-four prior cursors. | Terminal rendering, keyboard/mouse, project selection/search, resize, live service and 10,000-record qualification. |
| Task reader | Typed records retain original/effective payloads, immutable role assignments, unknown hosts, separate stop request/confirmation, linked successor and exact submission/finding/correction references. The fixture preserves different role labels when one agent acts as Tester and Fixer. | Task UI, revision/history paging, anchors, linked navigation and return to the selected board card. |
| Reports and Commander | The web report fixture deserializes with the two-Task cohort, two-hour median, seven daily buckets and independent status totals. Null drill-down fields are omitted from encoded filters. | Interactive Reports and Commander, mouse/keyboard drill-downs and same-snapshot comparison against web and live Formation. |
| Config and release | The package joins the existing Rust workspace and uses its shared HTTPS client and wire types. | Executable entry point and connection/profile UI, service-local Config, installed binary, live/remote checks, terminal lifecycle/performance/themes and browse-only trace. |

`frontend/tests/export_formation_fixture.mjs` reads the browser response handlers
directly, without a browser or service, and writes
`cli/apps/formation/tests/fixtures/web.json`. Run it with Node 26 from `frontend/`;
`--check` rejects drift without writing. The first cross-client deserialization
caught missing standard metadata fields in the browser fixture. The fixture now
includes server time, capabilities and cluster fields without relaxing the
shared terminal metadata contract.

Four wire tests and three board-controller tests passed. The Rust workspace
passed all sixty-eight tests at the wire-contract checkpoint; the subsequent
Formation-only run passed all seven tests and Clippy with warnings denied.
TypeScript, affected ESLint, deterministic fixture regeneration/check and the
browser's thirteen-status board journey also passed. There is no installable
Formation executable or terminal UI yet; these results qualify the contracts
and controller only.
