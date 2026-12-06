# Hangar CLI acceptance

Stage 9 CLI remains in progress, 2026-12-07. This record tracks
`DIRECTIVES/PLANS/HANGAR_CLI.md`; it does not close that plan or the twelve-plan
implementation goal. Hangar web passed its separate checkpoint first.

| Plan item | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Connect and navigate | Real PTY keyboard and mouse Nodes → filtered Instances → ended instance's Conversation; HTTPS with a deployment prefix and trusted fixture CA; wrong-service and unsupported-major rejection; local navigation during a 500 ms read; restored terminal modes. | Installed binary, real remote Hangar, full terminal release checks. |
| Large transcripts | Distinct matching entries, exact repeated text, literal wide/combining characters, inert terminal controls, older/newer immutable windows, expired-window recovery, explicit Latest, scroll anchors retained through resize and incoming entries, held-pointer invalidation. | Final scale, theme, tmux, idle and latency checks against the completed client. |
| Cluster administration | Keyboard-only and mouse-only SSH target entry, fingerprint approval, installed-identity confirmation, admission and retirement. Tests cover Main protection, live-work blockers, failed-probe draft retention, membership conflict refresh, a genuine 30-second read timeout after server-side admission, exact command replay, pending-removal reconciliation and named idle-Coordinator retirement. Group and harness catalogs also pass Add, Clone, Edit and Remove through both input methods, including multiline instruction preservation, paged template selection, invalid-model recovery, conflict refresh, live-reference blockers, lost-create replay and dirty-draft cancellation. | Installed-client administration against the real remote service. |
| Config, Commander and packaging | Connection/profile handling and preliminary read-only operator data are present. | Node-targeted typed Config edits, draft/conflict/readback behavior, dirty-profile protection, token sparkline and measured coverage, drill-downs, install and release checks. |

The four PTY scripts use an HTTPS fixture server and the directory records
exported from Hangar's browser fixtures. They run the real Rust executable and
terminal input paths. Their SSH checks and membership effects are simulated by
the fixture; they do not prove real SSH admission or native coding-tool turns.
The earlier live browser evidence remains in `HANGAR_WEB_ACCEPTANCE.md`.

Latest passing reports:

- `/srv/build/wingman-implementation/hangar-cli-read.json`
- `/srv/build/wingman-implementation/hangar-cli-transcript.json`
- `/srv/build/wingman-implementation/hangar-cli-membership.json`
- `/srv/build/wingman-implementation/hangar-cli-catalog.json`

`cargo test -p wingman-hangar --locked` passed all 21 tests, including bounded
directory state, stale replies, transcript observations, command replay,
membership and catalog guards, retained drafts and non-TTY startup. The shared
terminal package passed all 22 tests, including multiline editing. Hangar's Clippy check with warnings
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
