# Hangar CLI acceptance

Stage 9 CLI remains in progress, 2026-12-07. This record tracks
`DIRECTIVES/PLANS/HANGAR_CLI.md`; it does not close that plan or the twelve-plan
implementation goal. Hangar web passed its separate checkpoint first.

| Plan item | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Connect and navigate | Installed binary in real PTY keyboard and mouse Nodes → filtered Instances → ended instance's Conversation; HTTPS with a deployment prefix and trusted fixture CA; wrong-service and unsupported-major rejection; local navigation during a 500 ms read; restored terminal modes. | Real remote Hangar qualification. |
| Large transcripts | Installed binary: distinct matching entries, exact repeated text, literal wide/combining characters, inert terminal controls, older/newer immutable windows, expired-window recovery, explicit Latest, scroll anchors retained through resize and incoming entries, held-pointer invalidation. Common scale, theme, tmux, idle and latency checks pass. | Real remote Conversation qualification. |
| Cluster administration | Keyboard-only and mouse-only SSH target entry, fingerprint approval, installed-identity confirmation, admission and retirement. Tests cover Main protection, live-work blockers, failed-probe draft retention, membership conflict refresh, a genuine 30-second read timeout after server-side admission, exact command replay, pending-removal reconciliation and named idle-Coordinator retirement. Group and harness catalogs also pass Add, Clone, Edit and Remove through both input methods, including multiline instruction preservation, paged template selection, invalid-model recovery, conflict refresh, live-reference blockers, lost-create replay and dirty-draft cancellation. | Installed-client administration against the real remote service. |
| Config, Commander and packaging | Installed binary: node-targeted Config passes keyboard and mouse journeys: integer/object/boolean/enum fields, invalid-value retention, secret redaction, drift and offline-node inspection, conflict refresh, original-command replay, mismatched-target guards, effective-revision readback and dirty-profile departure. Commander passes absolute token totals, daily sparkline/history, partial and missing measurement coverage, measured zero, published count drill-downs, retained outage data and pointer invalidation during refresh. Cargo installation and common terminal release checks pass. | Installed Config and telemetry against real nodes. |

The six PTY scripts use an HTTPS fixture server and the directory records
exported from Hangar's browser fixtures. They run the real Rust executable and
terminal input paths. Their SSH checks and membership effects are simulated by
the fixture; they do not prove real SSH admission or native coding-tool turns.
The earlier live browser evidence remains in `HANGAR_WEB_ACCEPTANCE.md`.

Latest passing reports:

- `/srv/build/wingman-implementation/hangar-installed-read.json`
- `/srv/build/wingman-implementation/hangar-installed-transcript.json`
- `/srv/build/wingman-implementation/hangar-installed-membership.json`
- `/srv/build/wingman-implementation/hangar-installed-catalog.json`
- `/srv/build/wingman-implementation/hangar-installed-config.json`
- `/srv/build/wingman-implementation/hangar-installed-commander.json`
- `/srv/build/wingman-implementation/hangar-terminal-release/qualification.json`

`cargo test --workspace --locked` passed all 64 tests: 30 Hangar, 24 shared
terminal and 10 File Store checks. Hangar's tests cover bounded
directory state, stale replies, transcript observations, command replay,
membership and catalog guards, retained drafts and non-TTY startup. The shared
terminal package includes multiline editing and service-declared Config type
validation. Hangar's Clippy check with warnings
denied, workspace formatting and the affected Python lint checks also passed.

The membership timeout fixture commits admission once, withholds its response
past the client's actual read timeout, then verifies identical key, body and
precondition on retry. A preceding definite 412 response permits a fresh command
after refreshing membership. An uncertain command keeps its original target
and prevents closing or editing that operation until reconciled.

Catalog edits now submit only fields changed from the draft's baseline. After a
revision conflict, refreshing and saving preserves unrelated server edits.
The terminal PTY checks verify this for both catalogs. The corresponding web
correction passed both browser conflict tests, TypeScript checks and ESLint.

Config preserves the exact selected node, endpoint and revision for each write.
The PTY fixture verifies a stale readback keeps the accepted operation locked
without resending it. A wrong-node acknowledgement retains the original command
for reconciliation; a wrong-node read cannot replace the selected node's view.
Pending-restart and superseding-revision behavior have controller tests. The
profile journey cancels a dirty departure, preserves the draft, then explicitly
discards it before reconnecting and confirms the old target's draft is cleared.
The expanded shared browser Config fixture passed its targeted browser check,
TypeScript and ESLint checks.

The optimized binary was installed with `cargo install --path cli/apps/hangar
--locked` into an isolated prefix. All six feature scripts then passed against
that installed executable. Release qualification passed at 80×24 and 160×48,
with 10,000 server-side nodes and pages of 50. During 500 ms delayed reads,
30 local input samples per size measured p95 of 38.42 ms and 38.14 ms. Each
30-second motion-disabled idle trace produced zero output bytes. Mouse,
wide/narrow resizing, suspend/resume, dirty-dialog Ctrl-C review and mode
restoration passed. All six themes at truecolor, 256, 16 and monochrome passed;
attached isolated tmux navigation/resize and handled-failure restoration passed.
These release results use a test HTTPS server, not a native fleet.
