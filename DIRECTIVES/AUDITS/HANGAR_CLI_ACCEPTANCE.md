# Hangar CLI acceptance

Final qualification passed, 2026-12-07. This record tracks
`DIRECTIVES/PLANS/HANGAR_CLI.md`. Hangar web passed first. The native fleet uses
two SSH/host/workspace namespaces on one physical machine; the native CLI also
passed actual-service reads on Buran, a different physical computer. The six
functional scripts passed on the optimized artifact, and terminal regressions
passed after the shared suspend/repaint changes. See
[final acceptance](FINAL_ACCEPTANCE.md) for the evidence and scope.

| Plan item | Current evidence | Final disposition |
| --- | --- | --- |
| Connect and navigate | Installed binary in real PTY keyboard and mouse Nodes → filtered Instances → ended instance's Conversation; HTTPS with a deployment prefix and trusted CA; wrong-service and unsupported-major rejection; local navigation during a 500 ms read; restored terminal modes. Live admission and retained history pass against the native fleet. | Passed, including Buran access. |
| Large transcripts | Installed binary: distinct matching entries, exact repeated text, literal wide/combining characters, inert terminal controls, older/newer immutable windows, expired-window recovery, explicit Latest, scroll anchors retained through resize and incoming entries, held-pointer invalidation. Common scale, theme, tmux, idle and latency checks pass. Live search opens the real Task's prepared input and OpenCode result. | Passed in final integrated regression. |
| Cluster administration | Keyboard-only and mouse-only SSH target entry, fingerprint approval, installed-identity confirmation, admission and retirement. Tests cover Main protection, live-work blockers, failed-probe draft retention, membership conflict refresh, a genuine 30-second read timeout after server-side admission, exact command replay, pending-removal reconciliation and named idle-Coordinator retirement. Group and harness catalogs also pass Add, Clone, Edit and Remove through both input methods, including multiline instruction preservation, paged template selection, invalid-model recovery, conflict refresh, live-reference blockers, lost-create replay and dirty-draft cancellation. Live native admission, catalog clone/edit, custom-group retirement and Secondary retirement pass. | Passed; optimized functional regression passed. |
| Config, Commander and packaging | Installed binary: node-targeted Config passes keyboard and mouse journeys: integer/object/boolean/enum fields, invalid-value retention, secret redaction, drift and offline-node inspection, conflict refresh, original-command replay, mismatched-target guards, effective-revision readback and dirty-profile departure. Commander passes absolute token totals, daily sparkline/history, partial and missing measurement coverage, measured zero, published count drill-downs, retained outage data and pointer invalidation during refresh. Cargo installation and common terminal release checks pass. Native Secondary Config and reported token totals pass. | Passed in final deployment and Buran reads. |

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
30 local input samples per size measured p95 of 36.71 ms and 38.13 ms. Each
30-second motion-disabled idle trace produced zero output bytes. Mouse,
wide/narrow resizing, suspend/resume, dirty-dialog Ctrl-C review and mode
restoration passed. All six themes at truecolor, 256, 16 and monochrome passed;
attached isolated tmux navigation/resize and handled-failure restoration passed.
These release results use a test HTTPS server, not a native fleet.

`cli/tests/hangar_live_acceptance.py` then passed against actual service processes,
TLS, SSH daemons and isolated Main/Secondary host/workspace namespaces. It used
the installed executable to approve the observed fingerprint and admit the
Secondary, clone/edit both custom catalogs, retire a custom group, search the
real worker Conversation by Task and text, read the input and output, change the
Secondary heartbeat interval from 2 to 3 with revision-2 readback, and inspect
Commander. The native OpenCode Task reached Done on the Secondary and returned
its actual namespace hostname. Commander showed 8,290 reported tokens with 1/1
eligible turns reporting. Editing the harness to revision 3 preserved the
worker's bound revision 2. After confirmed thread loss, the CLI retired the
Secondary and its idle Coordinator, then inspected the ended worker and retained
Conversation through Instances filtered by its historical node ID.

Native report and terminal captures:
`/srv/build/wingman-implementation/hangar-cli-live-oejkeh5s/qualification.json`.
Its owned services, namespaces, provider threads and database were cleaned up.
The native test helper now issues CA-signed server certificates rather than
using a CA certificate as the server leaf. Python's strict certificate checks
and Rust's certificate checks remain enabled. The catalog Home/End correction
passed the updated installed catalog journeys, all 64 workspace tests, Clippy
and formatting; the full terminal release check was rerun after installation.
The browser membership/lost-response journey also passed with the new
certificate chain: `/srv/build/wingman-implementation/hangar-web-live-8rz5q0z_/qualification.json`.
