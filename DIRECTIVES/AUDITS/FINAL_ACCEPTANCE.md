# Final implementation validation

2026-12-07. All ten implementation stages have reached their recorded acceptance
checkpoints. The goal remains active: this ledger tracks final validation and
does not declare all twelve plans complete. `BACKEND.md` remains the delivery
checklist. No accepted specification was changed during these checks.

## Current runs

| Check | Evidence | Result |
| --- | --- | --- |
| Backend static checks | `/srv/build/wingman-implementation/final-python-lint.log` | Ruff passed. |
| Browser static checks | `/srv/build/wingman-implementation/final-web-static.log` | Workspace TypeScript and full ESLint passed. |
| Rust checks | `/srv/build/wingman-implementation/final-cli-format.log`, `final-rust.log` | Formatting, 87 workspace tests and Clippy with warnings denied passed. |
| All browser suites | `/srv/build/wingman-implementation/final-web.log` | 24 File Store, 62 Hangar and 45 Formation checks passed: 131 total. Includes the theme/accessibility, responsive and fixture journeys. |
| Independent wheel installs | `/srv/build/wingman-implementation/final-isolated-p94yxjcr/installation.json`, `final-wheel-install2.log` | Each service environment contains its own service and Wire, without either other service package. Database has its own environment. Dependencies use exported lockfile constraints. |
| Packaged migration and HTTPS checks | `/srv/build/wingman-implementation/final-isolated-validation.xml` | 13 passed. Imported the installed Database wheel; verified canonical/migration equivalence and seeds, schema compatibility, service grants, and each separately installed service's actual TLS/prefix listener. |
| Full backend, first final run | `/srv/build/wingman-implementation/final-backend.xml` | 461 passed, five timestamp assertion failures, no skips. Native OpenCode, Codex, model turns and node namespaces were enabled. |
| Timestamp assertion corrections | `final-removal-fixed.xml`, `final-catalog-fixed.xml` under the same artifact directory | All ten checks in the two affected files passed. Node removal now explicitly reads through a Honolulu session and compares the same instant with the UTC API value. Catalog retirement compares parsed UTC instants, accepting equivalent `Z` and `+00:00` encodings. Service behavior did not change. |
| Full backend after those corrections | `/srv/build/wingman-implementation/final-backend-rerun.log`, `final-backend-rerun.xml` | 466 passed, no skips, in 605.94 seconds. Native OpenCode, Codex, actual model turns and Linux node namespaces were enabled. |
| Six clients on one fresh deployment | `cli/tests/final_client_acceptance.py`; `/srv/build/wingman-implementation/final-six-client-vwc8yjws/qualification.json` | Passed against the independently installed wheels and a fresh database. Real two-round Task, Formation web/CLI snapshot and Config conflict, Hangar Task-linked Conversation, all three immutable CLI downloads, browser attachment download and anchored Conversation, and retained Formation detail with the other webapps offline. |
| File Store Commander rendering | `/srv/build/wingman-implementation/final-file-reader-vglukfvm/qualification.json` | Additional focused actual-service check passed after strengthening the six-client driver to wait for the Commander view and verify each visible metric. Three immutable downloads and Commander both passed; owned deployment cleaned up. |
| Optimized client artifacts | `/srv/build/wingman-implementation/final-optimized-install.log`, `cli-release-installed/bin/` | All three standalone binaries installed with the documented release-profile `cargo install` command. All six Hangar and all four Formation functional scripts passed against these artifacts; File Store's complete functional script also passed. |
| Hangar terminal regression | `final-hangar-functional.log`, `final-hangar-release/qualification.json` | All six functional scripts passed after the shared terminal changes. Full release check passed at 10,000 records, 500 ms delay, both sizes, 24 theme/depth combinations, attached tmux, suspend/resume and restoration. p95 was 44.49/48.67 ms; both 30-second idle traces emitted zero bytes. |
| Optimized File Store terminal regression | `final-file-store-optimized.log`, `final-file-store-optimized-release.json`, `final-file-store-optimized-tmux.txt`, `final-file-store-optimized-themes/` | Functional, release, tmux and theme checks passed. p95 was 38.76/38.97 ms at 80×24/160×48 with 500 ms API delay; both idle traces emitted zero bytes. Mouse, resize, suspend/resume and restoration passed. The earlier debug-binary p95 failure remains in `final-file-store-release.log`. |
| Remote-inclusive clean deployment | `/srv/build/wingman-implementation/final-six-client-6xzlkxfp/qualification.json` | Passed with optimized local clients, isolated service wheels and a fresh database. Native Hangar and File Store clients plus each webapp ran on Buran. Each remaining webapp was tested with the other webapps stopped, including real reads, Commander, visible API endpoint and reversible Config changes with revision readback. |
| Formation six-theme Config review captures | `frontend/tests/formation/visual.spec.ts` | Added the missing explicit review-form captures, accessibility and keyboard-focus checks. Initial expanded run used the read-only fixture, which has no Config endpoint. Operator-fixture correction and rerun remain pending. |

The initial isolated-install probe also exposed a harness issue: running Python
from a directory containing environments named `hangar/` and `formation/` made
them visible as namespace packages. The successful probe uses isolated Python
(`-I`) and confirms the installed package set. It did not require a wheel change.

## Plan reconciliation

Detailed stage evidence remains in the service acceptance records and client
README. These references preserve their narrower test scope; a fixture result
alone does not qualify a live service or a remote computer.

| Plan | Recorded checkpoint / final coverage | Still to close |
| --- | --- | --- |
| `BACKEND.md` | Backend acceptance matrix; independent wheel installs, 13 packaged migration/TLS checks and the clean six-client deployment passed. | Complete deferred-check reconciliation. |
| `BACKEND_API.md` | Common HTTP, schema, receipts, revision, paging and error tests are in the full backend suite. Live clients check metadata and TLS; the six-client traces distinguish read navigation from explicit Config writes. | Green final backend rerun. |
| `FILE_STORE_BACKEND.md` | Disk/S3 publication, concurrent/checksum/interrupted upload, previews, aliases and exact historical references have backend tests. Both clients retrieved immutable outputs in the final deployment. | Green final backend rerun and final requirement audit. |
| `HANGAR_BACKEND.md` | Registry, runtime, Conversation, chat, Shared Memory and telemetry are mapped in `BACKEND_ACCEPTANCE.md`. Final clean-deployment Conversation inspection passed. | Green full rerun; retain the connector qualification boundary below. |
| `FORMATION_BACKEND.md` | Lifecycle, serial turns, scope freeze, interruptions, replacement, libraries, board and reports have backend coverage. Final clean-deployment Task reconciliation passed. | Green full rerun and final requirement audit. |
| `BACKEND_DISPATCH.md` | Registration, durable acceptance/start/result, steering, stop, removal fences and follower notice coverage is mapped in the backend record. Final six-turn Task/Conversation/history/file agreement passed. | Green full rerun and final requirement audit. |
| `FILE_STORE_WEB.md` | All 24 browser checks passed again against a live File Store, including scale data. Final shared attachment download and deep link passed. | Remaining remote-client qualification. |
| `FILE_STORE_CLI.md` | Earlier download/fault/release evidence is in `cli/README.md`; binary rebuilt with current shared terminal code. Final three immutable submission downloads passed; focused Commander check also passed. | Remaining remote-client proof and affected terminal checks after shared changes. |
| `HANGAR_WEB.md` | All 62 browser checks passed again; actual two-node checkpoint is recorded separately. Final anchored Conversation and reload passed. | Remaining remote-client qualification. |
| `HANGAR_CLI.md` | Actual node/catalog/Conversation/Config/retirement checkpoint is recorded separately; binary rebuilt with current shared terminal code. Final Task-linked Conversation and Commander passed. | Remaining remote-client proof and affected terminal checks after shared changes. |
| `FORMATION_WEB.md` | All 45 browser checks passed again; actual-service and Buran browser evidence is in `FORMATION_WEB_ACCEPTANCE.md`. Final attachment and Conversation links passed. | Final overall requirement audit. |
| `FORMATION_CLI.md` | Terminal release, actual service, same-snapshot web/CLI report and Config conflict, native Buran reader and clean-deployment reconciliation passed. | Final overall requirement audit. |

## Boundaries and remaining integrated proof

- The actual review journeys run two distinct SSH/hostname/workspace namespaces
  on one physical host. Report that scope explicitly; it is not two physical
  Hangar servers. Formation's browser and native CLI were independently exercised
  on Buran over verified HTTPS through loopback-only SSH reverse forwards.
- All six clients now have actual-service remote evidence: Formation's separate
  checkpoint and the remote-inclusive clean deployment above cover the browser
  and native terminal on Buran. Native compilation alone was not counted as proof.
- File Store and Hangar terminal regressions after the shared suspend/repaint
  changes passed. Formation's release command and four functional scripts had
  already passed after those changes; its four scripts also passed against the
  optimized artifact.
- Claude Code is not advertised as an available runtime connector. Its installed
  programmatic handshake was inspected, but authenticated turn/control checks
  could not run without authenticated access. OpenCode and Codex have native
  execution coverage. Preserve this limitation in the completion report.
- The first PM request and worker-question relay are explicitly labeled proposals
  in the plans. They have not been silently promoted into accepted behavior.
  Ordinary-error continuation and permanently stalled attachment disposition
  also retain their recorded specification boundaries.
- Close the goal only after reviewing the final results against all twelve plans,
  accounting for deferred checks, and verifying Task history, Conversations,
  immutable file hashes, board state and report drill-downs agree.

The six-client run completed Task
`01a24e00-587d-7aac-9bd4-106672221646` at history sequence thirteen. All service
entry points came from `final-isolated-p94yxjcr`, including the separate Database
wheel's migration command. Formation's browser response exactly matched the CLI
snapshot; their daily drill-downs selected that Task. Hangar CLI searched its
Tester Conversation and read result entry six with `value=3` and the Task ID.
Commander reported six eligible turns. File Store CLI downloaded the initial
submission and both fixes as three eight-byte files and verified their hashes.
Hangar and File Store navigation traces contained seven and fifteen GET requests
respectively, with no writes. Browser links retrieved the exact original bytes
and the final Conversation entry, including after a deep-link reload. After
stopping Hangar and File Store web, Formation still showed all thirteen Task
entries and immutable attachment references. Owned services, threads, namespaces,
database and browsers closed successfully.

Native Darwin arm64 builds of Hangar and File Store also passed in separate
install prefixes under Buran's `/tmp/wingman-formation-cli.5DPvd3/`. Their source
matches the current production source for those clients and the shared crates
(`git diff 2d3e342..HEAD` was empty for those paths). Build logs are
`final-buran-hangar-build.log` and `final-buran-file-store-build.log` under the
artifact directory. Their actual-service remote journeys subsequently passed in
`final-six-client-6xzlkxfp`, including visible endpoint/CA captures and terminal
restoration. Buran's owned remote directories are
`/tmp/wingman-hangar-live.TnmZol` and `/tmp/wingman-file_store-live.guvUm1`.
Its browser directories are `/tmp/wingman-hangar-web.1p6k8R` and
`/tmp/wingman-file_store-web.yem5ug`. The browser Config sequences were 1→2→3,
restoring the original heartbeat interval and preview cap. Its File Store trace
contains GET and HEAD reads, with only the two explicit Config PATCH writes.
