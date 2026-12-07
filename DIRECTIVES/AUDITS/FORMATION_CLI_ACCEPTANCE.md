# Formation CLI acceptance

Stage 10 terminal acceptance passed, 2026-12-07, including actual-service and
native remote-client qualification. Formation web passed its preceding checkpoint.
This record follows `DIRECTIVES/PLANS/FORMATION_CLI.md`. Final reconciliation,
optimized functional regression and the six-client clean deployment passed;
see [final acceptance](FINAL_ACCEPTANCE.md). Earlier checkpoints remain below.

| Plan item | Current evidence | Final disposition |
| --- | --- | --- |
| Board and Projects | Typed Project, board and lane records consume the web response fixture. All thirteen statuses retain their exact labels in six lanes. The board controller cancels superseded reads, rejects an old project/endpoint reply, retains selection and timestamp on page failure, rejects a mismatched snapshot and preserves a selected Task when it moves lanes. Pages request at most twenty-five cards; each lane retains one current page and at most sixty-four prior cursors. The installed binary now renders wide lane columns and a narrow single lane, with keyboard/mouse selection, paging, combined assignment filters, Project search/detail/board selection and resize during delayed reads. Actual-service Project and board navigation also passed locally and on Buran. | Passed in final deployment. |
| Task reader | Typed records retain original/effective payloads, immutable role assignments, unknown hosts, separate stop request/confirmation, linked successor and exact submission/finding/correction references. The fixture preserves different role labels when one agent acts as Tester and Fixer. The installed reader displays payloads, attachments, role pairs, exact status and saved phase. Revision-pinned history, bounded entry lookup, corrections, successor navigation and reader anchors passed the PTY history checkpoint below. Actual-service initial submission, two fixes, their findings and final Done passed locally and on Buran. | Passed in final deployment. |
| Reports and Commander | The web report fixture deserializes with the two-Task cohort, two-hour median, seven daily buckets and independent status totals. Null drill-down fields are omitted from encoded filters. Interactive Reports and Commander passed the fixture and actual-service checkpoints below. The running webapp and CLI returned the same report and Task IDs at one snapshot. | Passed in final deployment. |
| Config and release | The installed executable uses the shared HTTPS client, service/version guards, connection/profile form, themes, keyboard/mouse input and terminal lifecycle. Fixture release checks passed. Actual web-vs-CLI Config conflict, retained draft, fresh review, readback and restoration passed; Buran's native binary completed real-service reads with only GET requests. | Passed in final deployment. |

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
browser's thirteen-status board journey also passed. Those initial results qualified the contracts and controller only; the installed
UI checkpoint below adds concrete terminal journeys.

The first installed UI checkpoint passed from
`/srv/build/wingman-implementation/cli-installed/bin/wingman-formation` against
real HTTPS endpoints backed by the browser response handlers. This fixture
server starts without PostgreSQL or another Wingman service. Its API base retains
`/formation-api/api/v1`; certificates come from the existing web test preparation.
The binary checked Formation API major one before enabling reads. Separate wrong
service and unsupported major cases issued only metadata reads and displayed the
reported mismatch in the Connection reader. Help/version and noninteractive
startup also passed without entering terminal modes.

Real PTY keyboard navigation reached all thirteen exact statuses, including
Cancelled after scrolling the narrow Closed lane. Queue paging moved forward
twice and back once at the captured snapshot. Combined Project, agent, Fixer role
and recorded-node filters returned one Task with a single agent in several
roles. Mouse input opened a Task payload and Project resources, chose the Project
board, paged that filtered board and restored All projects. Task/Project filter
changes close an open inspector before requesting the new collection. The
regression for All projects while inspecting a Task failed before that correction
and passed afterward.

A 500 ms delayed read left Help responsive within the 400 ms observation bound.
A subsequent Project search survived a resize to 80 by 24 and a late response for
the prior search. The failed-refresh case retained the last timestamped board.
Requests in the resulting trace were all GETs. Keyboard and pointer exits both
restored terminal modes. This is fixture qualification, not actual Formation
service or physical remote-client qualification.

Cross-client paging exposed an overstrict fixture comparison: it treated URL
parameter order as part of filter identity. The browser fixture now normalizes
filter keys while retaining snapshot and filter-value checks. The isolated HTTP
probe first reproduced the rejection; the new browser regression and filtered
terminal paging then passed. Eight affected browser checks passed. Fixture
regeneration remained deterministic.

The Rust workspace passed all seventy-four tests during this UI checkpoint; the
latest targeted Formation run passed ten tests and Clippy with warnings denied.
The installed binary was rebuilt after the inspector/filter correction. The real
PTY journey passed again, with evidence under
`/srv/build/wingman-implementation/formation-cli-read/`: `qualification.json`,
`keyboard-lanes.txt`, `delayed-project.txt` and `fixture/requests.jsonl`.

Run `uv run --python 3.15 --script cli/tests/formation_read_acceptance.py
--binary /path/to/wingman-formation --report-directory /path/to/artifacts` from
the repository root, with the project's Node 26 toolchain available. The script
starts and closes its owned fixture process. At that checkpoint, Reports,
Commander and remote Config remained unimplemented. The later checkpoints below
record subsequent work; the full plan and final validation remain open.

The Task reader checkpoint passed all seventy-seven Rust workspace tests and
Formation Clippy with warnings denied. The installed binary passed the existing
board/Project PTY journey again and the new history journey at 80 by 24, 160 by
48 and 240 by 48. Its HTTPS endpoint uses the same web lifecycle handlers;
these results do not qualify the actual Formation service or a remote computer.

The history journey verified two testing/fixing rounds with the same identity in
two recorded roles, the verdict's exact submitted attachment, and the correction
alongside its original. Revision four retained the scope amendment; Current
returned to revision sixteen. A seventy-two-entry history paged forward and
back. Appending entry seventy-three advanced the announced head without moving
the selected entry or its scrolled body. Loading Current then exposed it. An
off-page reference issued bounded reads of at most one hundred entries; a 503
kept the current entry readable, and retry opened the original. Stop request
and confirmation remained distinct at historical revision seven. Opening the
successor and returning restored the original Task entry and filtered board card.
Terminal Blocked, an unknown recorded node, pointer entry/link selection and
clean exit were also checked. All navigation requests were GETs.

Evidence is under `/srv/build/wingman-implementation/formation-cli-history/`:
`qualification.json`, `narrow-history.txt`, `paged-history.txt`, `run.log` and
`fixture/requests.jsonl`. Run `cli/tests/formation_history_acceptance.py` with
the same arguments as the read script. The fixture export still passed its
no-write drift check; affected JavaScript ESLint and Python Ruff also passed.


The Reports/Commander checkpoint passed all eighty-one Rust workspace tests and
workspace Clippy with warnings denied. The installed binary passed the board,
Project, history and report PTY journeys. Reports and Commander use the same
HTTPS handlers as the browser fixture, without another service or webapp running.
Their actual Formation service and physical remote checks remain open.

A mouse and Enter selected the same daily bucket and Task ID at the same
snapshot. Changing a Task afterward did not change that captured drill-down.
The next UTC day selected the other Done Task. The two-Task Done cohort displayed
a two-hour median; narrowing to one Assignee and its recorded host displayed a
three-hour median. An empty completion window showed zero and no median while
current status counts stayed independent. Invalid dates caused no request.
Failed refresh retained the last observation. Commander showed two Projects,
four working Tasks after the fixture mutation, two seven-day completions, and
labeled measured zeroes. Its Project, Reports and board links were exercised.
The report trace contained only GETs and no unsupported pagination parameter on
aggregate endpoints.

This journey exposed two issues fixed before acceptance. Refresh notices moved
rows during a pointer click; the chart now reserves the notice row, with an
explicit 500 ms refresh-position regression. The PTY driver stopped answering
cursor queries once it waited for exit; it now handles those replies through
shutdown. The exit-after-resize journey then passed with terminal modes restored.
The preceding board and history journeys also passed with that driver change.

The board now sends and validates a report's snapshot during initial capture.
A separate regression also reproduced an invisible selected Task after refresh
removed its card. Refresh now chooses a visible card when it cannot preserve the
selected identity; all five board-controller tests passed after that correction.

Evidence is under `/srv/build/wingman-implementation/formation-cli-report/`:
`qualification.json`, `narrow-report.txt`, `commander-report.txt`, `run.log`,
`rust.log` and `fixture/requests.jsonl`. Run
`cli/tests/formation_report_acceptance.py` with the same arguments as the other
PTY scripts. Affected Ruff, ESLint and the no-write wire fixture check passed.
Config and the complete release/integration gates remain open.


The Config controller and installed UI checkpoint passed all eighty-six Rust
workspace tests and workspace Clippy with warnings denied. All four installed
PTY journeys passed again against the final binary: board/Projects, history,
Reports/Commander and Config. Ruff, affected ESLint and the no-write fixture drift
check also passed. Config now has a delivered UI; release qualification remains
in progress.

The Config journey began at concurrency eight. A conflicting revision changed it
to ten, retained the draft twelve, and required a fresh review before Apply.
A lost response and an explicitly pending operation each retried the same
endpoint, request body, ETag and idempotency key. An accepted revision with stale
readback stayed unresolved; only a matching revision and value released the
edit. Wrong-target reads retained the previous values, and a missing ETag could
not produce a write. The four controller tests also exercised wrong-target
acknowledgements and cancellation of old reads.

Kept drafts and unsubmitted field text survived cancelling departure. Discard
restored the fetched values before navigation or exit. Esc preserved Config
reader focus, including an 80 by 20 viewport after a read failure; normal 80 by
24 and 160 by 48 paths also passed. The secret remained a configured/read-only
indicator. The trace recorded seven PATCH attempts, all to `/config`, all changing
only `dispatch_concurrency`; other requests were GETs. Terminal restoration
passed.

Evidence is under `/srv/build/wingman-implementation/formation-cli-config/`:
`qualification.json`, `narrow-config.txt`, `run.log`, `rust.log` and
`fixture/requests.jsonl`. Use `cli/tests/formation_config_acceptance.py` with the
same binary/report arguments as the other scripts. The conflict is injected in
the shared browser response handler; a conflict with an actual running web client
against Formation remains an integration check. Physical remote access, 10,000
records, complete theme/depth, suspend/tmux, latency, idle/cache measurements and
final integrated validation are still open.


The terminal release checkpoint passed, including all four functional journeys
again after the shared terminal fixes. The Rust workspace passed eighty-seven
tests and Clippy with warnings denied. Ruff, affected ESLint and the unchanged
wire-fixture drift check also passed. This closes the fixture-based terminal
scale, theme/depth, idle, latency, tmux, suspend and restoration gates. Actual
Formation-service and final integrated qualification remain open.

The complete release command used 10,000 server-side Tasks and 500 ms simulated
API delay. At 80 by 24 and 160 by 48, p95 local input-to-paint was 39.93 ms and
39.59 ms. Attached tmux measured 39.58 ms, below the 50 ms target. Both regular
board views emitted zero bytes in thirty-second idle observations. The narrow
Task history also emitted zero bytes for thirty seconds while unchanged head
polls continued. Eighty forward lane pages and recovery beyond sixty-four saved
cursors retained bounded windows. Responses contained at most twenty-five items;
RSS grew 32 KiB and 52 KiB between pages ten and eighty in the two regular runs.
The independent board regression exercised one hundred pages, capped prior
cursors at sixty-four and restored the initial snapshot window.

All twenty-four theme/depth combinations exercised Board, Task history, Reports,
Config, its edit form and Commander with keyboard input. The isolated attached
tmux run forwarded a card click, retained Task selection through resize,
suspended the foreground CLI and resumed it with `fg`, then returned to the
shell. Its test shell disables startup files, history and line editing so the
observed terminal modes belong to the explicit job-control sequence. Raw mode,
echo, cursor, paste, mouse and alternate-screen restoration passed for ordinary
exit, Ctrl-C, SIGTERM, an invalid-theme error and suspend/resume. Every service
request in the release trace was GET.

The run reproduced a real resume failure after resize. Ratatui's `clear()` queried
the cursor while Crossterm's asynchronous event reader was waiting, causing a
cursor-position timeout. The shared full-screen session now repaints through
viewport resize without a synchronous cursor query. The targeted regression
first reproduced the failure and then passed external SIGTSTP and Ctrl-Z at both
widths. All four functional journeys passed with that correction.

Native remote qualification also passed on Buran, Darwin arm64. The CLI was built
from committed production source in `/tmp/wingman-formation-cli.5DPvd3`, using its
existing rustup-managed Rust 1.100.0 toolchain. Only the Formation executable was
installed there. It read the Atlantis-hosted controlled fixture over verified
HTTPS through a loopback-only SSH reverse forward. Both widths passed resize,
external SIGTSTP, Ctrl-Z, stopped-process shell modes and resumed input. This
exercised macOS's native signal eighteen; Atlantis uses signal twenty. All three
CLI clients now obtain that signal from the platform rather than hard-coding it.
This remote result qualifies the fixture-backed native client, not actual
Formation service integration or two physical agent-runtime hosts.

Release evidence is under
`/srv/build/wingman-implementation/formation-cli-release/`: `qualification.json`,
`run.log`, regular and tmux captures, all twenty-four `.txt`/`.ansi` theme captures
and `fixture/requests.jsonl`. The focused regression is under
`/srv/build/wingman-implementation/formation-cli-suspend/`. Native build and remote
suspend records are under `/srv/build/wingman-implementation/formation-cli-remote/`,
including `build.json`, `build.log`, `suspend-qualification.json` and the returned
terminal captures. Owned fixture processes and the reverse forward were closed;
the isolated remote build and evidence remain available for review.


The actual-service checkpoint passed with `formation_live_acceptance.py` and
the installed binary. A fresh disposable database ran all migrations and actual
File Store, Formation and two Hangar processes. The six real OpenCode turns
produced initial submission, findings, fix, findings, fix and Done. Backend
assertions verified six Conversation inputs, six results, their Formation links,
and exact immutable bytes `VALUE=1`, `VALUE=2` and `VALUE=3`, each with a newline.
The nodes have separate SSH/hostname/workspace namespaces on one physical host.

With every webapp still shut down, the terminal opened the Project and board,
read entries 3/5/7/9/11/13 with the correct acting roles and stored hashes, followed
Done's reference to fix entry eleven, selected historical revision five, and
returned to current revision thirteen. Reports displayed one Done Task and
rounded its 86.534467-second median to 1m 27s. The daily drill-down opened that
same Task, and Commander was readable. This phase issued only GET requests.

Formation web then started at its own HTTPS origin and path prefix. Its report
response exactly matched the terminal's captured report, including snapshot,
as-of time, daily buckets, median and current status totals. Both daily links
opened Task `01a24df0-1d7d-78d3-81d4-8da77bfc350c`. The webapp applied concurrency
ten while the terminal held a reviewed draft twelve at revision one. The CLI's
write received 412, retained twelve, read ten and required a new review. Apply
then read back twelve at revision three; restoring the original setting read
back revision four. Its only writes were three Config PATCH attempts: 412, 200,
200. The browser trace records its own explicit Config mutation separately.

Buran's previously built Darwin arm64 binary then repeated the same actual Task
reader, historical revision, immutable handoffs, report drill-down and Commander
journey. Its eighteen observed requests were GETs. It checked Formation metadata
and version `wingman-formation 0.1.0`, with verified HTTPS through a loopback-only
SSH reverse forward. No other CLI executable was included in its test PATH.
Both local and remote clients restored terminal modes on exit.

Evidence is under
`/srv/build/wingman-implementation/formation-cli-live-g6w9iset/`: top-level
`qualification.json`, `review/qualification.json`, terminal captures and
`cli/requests.json`, `cli/browser.json`, `cli/browser-trace.zip`,
`cli/same-snapshot-web.png`, and `remote/result/qualification.json` with its
captures and `remote/requests.json`. Owned services, model threads, namespaces,
database, browser and reverse forward closed successfully. Buran's public
certificate and terminal evidence remain in
`/tmp/wingman-formation-live.qj2MJJ`. This qualifies a remote client on a second
physical computer; the agent runtimes remain on one physical computer.
