# Final implementation validation

2026-12-07. Final acceptance passed for the implemented behavior in all twelve
plans, including the final `BACKEND.md` delivery checklist. All ten stages and
the integrated deployment have recorded evidence below. Explicit workflow
proposals retain their proposal status; qualification limits are listed below.
Accepted SPECS, FE_SPECS and CLI_SPECS are unchanged from the pre-implementation
review at `e65165e`.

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
| Formation six-theme Config review captures | `frontend/tests/formation/visual.spec.ts`; `/srv/build/wingman-implementation/final-formation-form-themes-fixed.log` | All 45 Formation checks passed again, including six explicit Config review captures, zero Axe violations and keyboard-focus restoration. The initial expanded run's wrong read-only fixture was corrected to the operator fixture. |

The initial isolated-install probe also exposed a harness issue: running Python
from a directory containing environments named `hangar/` and `formation/` made
them visible as namespace packages. The successful probe uses isolated Python
(`-I`) and confirms the installed package set. It did not require a wheel change.

## Plan reconciliation

Detailed stage evidence remains in the service acceptance records and client
README. These references preserve their narrower test scope; a fixture result
alone does not qualify a live service or a remote computer.

| Plan | Recorded checkpoint / final coverage | Disposition |
| --- | --- | --- |
| `BACKEND.md` | Backend acceptance matrix; independent wheel installs, 13 packaged migration/TLS checks and the clean six-client deployment passed. | Passed; delivery checklist closed. |
| `BACKEND_API.md` | Common HTTP, schema, receipts, revisions, paging, UTC timestamps, errors and service ownership passed in the 466-test suite. Actual clients verify metadata/TLS; traces separate read navigation from explicit Config writes. | Passed. |
| `FILE_STORE_BACKEND.md` | Disk/S3 publication, concurrent/checksum/interrupted uploads, previews, aliases and exact historical references passed. Both clients retrieved immutable outputs in the final deployment. | Passed. |
| `HANGAR_BACKEND.md` | Registry, two-node membership/restart, distinct runtime threads, native OpenCode/Codex, Conversation, chat, Shared Memory and telemetry passed. Final Conversation inspection also passed. | Passed for qualified connectors; Claude qualification limit retained below. |
| `FORMATION_BACKEND.md` | Projects/PMs, libraries, immutable assignments, serial lifecycle, scope freeze, interruptions, replacement, board/reports and exact citations passed. Final Task reconciliation passed. | Passed; unaccepted request/relay proposals remain proposals. |
| `BACKEND_DISPATCH.md` | TLS/WSS registration, durable acceptance/start/result, replay, steering, stop, removal fences and follower notices passed. Final six-turn Task/Conversation/history/file agreement passed. | Passed for the specified Task/notice protocol; proposed request frames remain unimplemented. |
| `FILE_STORE_WEB.md` | All 24 browser checks passed, including scale, previews/downloads, Config, Commander, themes, accessibility and responsive views. Buran read/download/reload and Config 1→2→3 passed with other webapps off. | Passed. |
| `FILE_STORE_CLI.md` | Fault/integrity/collision/cancel, Config, Commander and profile journeys passed against the optimized installed artifact. Release/tmux/theme checks and native Buran immutable downloads passed. | Passed. |
| `HANGAR_WEB.md` | All 62 browser checks and native membership/catalog/Conversation/Config/retirement checkpoints passed. Buran anchored Conversation/reload, Commander and Config restoration passed independently. | Passed. |
| `HANGAR_CLI.md` | All six functional scripts passed on the optimized artifact. Real node/catalog/Conversation/Config/retirement, terminal release and Buran Task-linked Conversation/Commander passed. | Passed. |
| `FORMATION_WEB.md` | All 45 checks passed, including added six-theme Config review captures. Actual two-round Task, exact links, same-snapshot reports, Config conflict and Buran browser passed. | Passed. |
| `FORMATION_CLI.md` | Four functional scripts passed on the optimized artifact. Terminal scale/release, actual service, same-snapshot web comparison, Config conflict, native Buran reader and final clean deployment passed. | Passed. |

## Qualification boundaries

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
- The final audit reconciled all twelve indexed plans, the common client gates
  and previously deferred checks. Task history, Conversations, immutable file
  hashes, board state and report drill-downs agree. The original specification
  findings are separately reconciled in `OPEN_SPEC_FINDINGS.md`; their remaining
  proposal/policy boundaries are not silently treated as approved features.

The final optimized/remote deployment completed Task
`01a24e1c-e129-713c-aa7e-aeb5935dedd9` through initial submission, two findings,
two fixes, retesting and Done. Its recorded nodes were
`wingman-main-378c3598` and `wingman-secondary-6c6efb5d`. The real-turn helper
verified six prepared Conversation inputs, six results and all six returned
Formation links. Each immutable eight-byte submission was retrieved and hashed
after the mutable workspace copy had been overwritten. Both clients and the
report-selected board resolved the same Task. The remote browser checks restored
their original Config values, and owned processes, threads, database, browser
contexts, reserved sockets and SSH forwards closed successfully.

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
