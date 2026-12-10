# Wingman terminal clients

`wingman-file-store` is an independently installed, full-screen Rust client for
File Store. It browses immutable objects, attachment names and bounded text
previews; downloads verified originals; edits the service's preview limit; and
shows Commander totals and daily drill-downs. It connects directly to HTTPS.

`wingman-hangar` independently connects to Hangar. It manages node membership,
custom groups and harnesses; inspects instances and stored Conversations; edits
an explicitly selected node's Config; and shows reported token usage with
measurement coverage. Each terminal client runs independently of its webapp.

`wingman-formation` provides the read-only board, Project search/detail, Task
payloads, immutable roles, revision-pinned history, Reports, Commander, remote
Config and connection/profile settings. Terminal release and actual-service
qualification passed, including a native remote client and web/CLI comparisons.
Final six-client, clean-deployment and remote qualification passed. Recorded
evidence and qualification boundaries are in
`DIRECTIVES/AUDITS/FINAL_ACCEPTANCE.md`.

## Install and connect

From this directory, with the stable Rust toolchain:

```sh
cargo install --path apps/file-store --locked
wingman-file-store --url https://files.cluster.example/api/v1 --ca-file /path/to/cluster-ca.pem
cargo install --path apps/hangar --locked
wingman-hangar --url https://hangar.cluster.example/api/v1 --ca-file /path/to/cluster-ca.pem
cargo install --path apps/formation --locked
wingman-formation --url https://formation.cluster.example/api/v1 --ca-file /path/to/cluster-ca.pem
```

Install the Coding terminal and desktop clients independently. Desktop builds
require `pkg-config`, GTK 4.10 or later and libadwaita 1.4 or later.

```sh
cargo install --path apps/coding --locked
cargo install --path apps/coding-desktop --locked
install -Dm644 apps/coding-desktop/org.wingman.Coding.desktop \
  "${XDG_DATA_HOME:-$HOME/.local/share}/applications/org.wingman.Coding.desktop"
```

With the Cargo binary directory on `PATH`, run `wingman-coding` in a terminal
or launch **Wingman Coding** from the desktop menu. Both use the selected
profile's `hangar` section for instances and Conversations, `formation` for
Projects and Tasks, and `file_store` for attachments. Give each configured
section its service `url` and, for private TLS, its `ca_file`.

Coding reopens your last open thread for the deployment, or the first open
thread on a fresh installation. Use `--thread UUID` on either native client
to open a particular conversation. On desktop, use the Inbox to find a
thread by name, workspace or node. Use **New thread** to choose the coding
tool, model and reasoning level.

In the terminal, start typing in a writable thread. Enter inserts a newline
and Ctrl-S sends. Click the thread title or choose **Threads** from Ctrl-P
to open the left switcher. Arrow keys select a row, Enter opens it, and Esc
returns to the draft. Ctrl-P also gives access to New thread, attachments
and model settings. Type `/theme` and press Ctrl-S to preview themes. Enter
saves the selection and Esc restores the previous theme.

The endpoint may include a deployment path prefix. The client verifies the
certificate against host trust and any additional CA bundle, then checks the
service kind and API major before enabling operations. Help and version work
without a terminal. Normal operation requires interactive stdin and stdout.

Endpoint precedence is `--url`, `WINGMAN_FILE_STORE_URL`, then the selected local
profile. Hangar uses `WINGMAN_HANGAR_URL` and the profile's `hangar` section.
Formation uses `WINGMAN_FORMATION_URL` and the `formation` section.
`--profile NAME` selects a profile; `--config PATH` selects another
profiles file. With no endpoint, the client opens Connection. Explicit overrides
stay temporary until Save local profile is selected.

The default profile file is the user's config directory plus
`wingman/clients.toml`, for example:

```toml
[profiles.default.file_store]
url = "https://files.cluster.example/api/v1"
ca_file = "/path/to/cluster-ca.pem"
theme = "material-dark"
mouse = true
motion = false
```

Connection settings belong to this client. Config changes the connected
service. A Config draft remains available after a revision conflict. If a write's
response is lost, Apply/retry reuses its original endpoint, revision and
idempotency key. Resolve that command before changing the connection.

## Controls

| Intent | Keys |
| --- | --- |
| Move / open | Arrows or j/k; Enter |
| Focus controls | Tab / Shift-Tab; Enter activates |
| Focus list or inspector | Left / Right |
| Menu / action palette / help | m / Ctrl-P / ? |
| Filters / paging / refresh | /; Page Up/Down; r |
| Download / cancel transfer | d / x |
| Attachment name / more names / first names | a / n / b in file detail |
| Edit / apply remote Config | e / a on Config |
| Edit / save local connection | e / s on Connection |
| Close / quit / suspend | Esc / q or Ctrl-C / Ctrl-Z |

Text fields consume typing and bracketed paste. Ctrl-A/E move to the start/end;
Ctrl-U clears a field; Ctrl-K clears after the cursor. Mouse clicks activate the
same controls and wheel scrolling follows the pane beneath the pointer.
`--no-mouse` leaves native terminal selection available. Quit reviews unsubmitted
remote drafts and active transfers. Suspend and exit restore terminal modes.

Downloads stream to an exclusive temporary file beside the chosen destination.
Size and SHA-256 must match before publication. Existing destinations survive;
choose another filename if one already exists. Cancellation or a failed transfer
removes partial bytes. Browsing remains usable during a transfer.

Six themes are available through Connection: Material, Monokai and Solarized,
each light or dark. Terminal capabilities select truecolor, 256 colors or 16
colors; `NO_COLOR` selects monochrome. Catalog requests contain at most 50 rows.
The cache retains four pages and backward cursor history retains 64 entries.

## Validation

```sh
cargo fmt --all --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
```

The installed-client acceptance scripts reuse the disposable File Store web
fixture. Generate its certificates with `node tests/prepare.mjs` from
`frontend/`. Start `frontend/tests/live_file_store.py` using the backend uv
workspace and `WINGMAN_TEST_DATABASE_URL` pointing to a disposable PostgreSQL
server on which test databases may be created and dropped. The fixture creates
its own database and 10,006 catalog records. It binds HTTPS on port 58412.

From the repository root, pass the actual installed executable:

```sh
uv run cli/tests/file_store_acceptance.py --binary /path/to/wingman-file-store
uv run cli/tests/terminal_release.py --binary /path/to/wingman-file-store --report /tmp/wingman-cli-release.json
uv run cli/tests/tmux_acceptance.py --binary /path/to/wingman-file-store --report /tmp/wingman-cli-tmux.txt
uv run cli/tests/terminal_themes.py --binary /path/to/wingman-file-store --report-directory /tmp/wingman-cli-themes
```

These cover download integrity and injected faults, Config conflict/replay,
connection recovery, 500 ms delayed reads, local input-to-paint measurements,
30-second idle traces, suspend/resume, terminal restoration, attached tmux input
and resizing, and all themes at reduced color depth. `terminal_release.py` tests
80×24 and 160×48 and requires p95 local input-to-paint below 50 ms. Fault injection
runs in a test HTTPS proxy; the service runs unchanged.

## Hangar journeys

Nodes opens Instances with the selected node filter; an instance opens its
lifetime Conversation, including after it has ended. Search exposes each
matching entry separately. Transcript windows stay fixed while new entries
arrive; `l` explicitly opens Latest. Use `[` / `]` for adjacent entries and
Page Up/Down for older/newer windows. Stored text renders as inert cell content.

On Nodes, `a` opens SSH admission and `d` reviews removal. The backend verifies
the SSH fingerprint and installed identity. On Groups or Harnesses, `a`, `c`,
`e` and `d` add, clone, edit and remove a custom definition. Built-ins remain
protected. Multiline editors accept literal paste; Ctrl-S or F2 keeps the value.
Unknown write outcomes retain the original request for an exact retry.

On Config, `t` chooses the node, Enter or `e` edits a setting, `v` reviews changes
and `a` applies them. Successful acknowledgement stays locked until readback
confirms the revision and values. `g` inspects Commander-handle drift. Commander
shows absolute reported tokens, daily history and reporting coverage; `?` in
the sparkline means missing measurement and `_` means measured zero. Count
drill-downs use the routes published by the service.

The six `cli/tests/hangar_*_acceptance.py` fixture scripts (`read`, `transcript`,
`membership`, `catalog`, `config`, `commander`) take `--binary` and `--report`.
They reuse records exported from the web fixtures. They exercise real terminal
input over HTTPS, including simulated failures and SSH effects. The release
script adds real PTYs, isolated attached tmux, all 24 theme/depth combinations,
10,000 records, latency and idle measurements, resize, suspend and restoration:

```sh
uv run cli/tests/hangar_terminal_release.py --binary /path/to/wingman-hangar --report-directory /tmp/wingman-hangar-release
```

For actual service integration, use a disposable PostgreSQL server and the
backend workspace:

```sh
uv run --project backend --all-packages --with pexpect --with pyte cli/tests/hangar_live_acceptance.py --binary /path/to/wingman-hangar
```

Set `WINGMAN_TEST_DATABASE_URL` to a test administrator DSN first. This creates
and removes its own database, service processes, TLS material, SSH daemons,
OpenCode threads and Main/Secondary host/workspace namespaces. It performs real
SSH admission, catalog changes, one model-backed Task, Conversation search,
node Config, telemetry and retirement. Both nodes run on one physical machine;
it does not qualify physical two-computer deployment.

## Formation journeys

Left/Right changes board lane; Up/Down or j/k selects a card. Enter or clicking
opens its Task payload and fixed roles. Wide terminals show as many readable
lanes as fit; narrow terminals show one lane. Projects has search, resources and
a Project board action. All projects clears only the Project filter. `/` opens
board filters or Project search. Esc closes detail. Left/Right chooses
list/detail focus while an inspector is open. Server reads run independently of
local input. Queue pages request twenty-five cards at one snapshot.

The Formation PTY read script serves the same response handlers as the browser
suite over HTTPS. It requires the project's Node 26 executable in PATH:

```sh
uv run --python 3.15 --script cli/tests/formation_read_acceptance.py --binary /path/to/wingman-formation --report-directory /tmp/wingman-formation-read
```

It covers all thirteen statuses, paging, assignment filters, keyboard and pointer
paths, basic Task inspection, Project selection, resize during delayed reads,
failed-refresh retention, service/version guards, browse-only requests and clean
terminal restoration. This fixture check does not close Formation's live-service,
remote-client or complete terminal release qualification.

In a Task inspector, `h` opens history and `b` returns to payloads. `[` and `]`
select an entry; Up/Down scroll its body. Page Up/Down changes the history page.
`v` selects a revision, `c` loads current state, and `l` opens entry and Task
links. Esc returns from a reference or successor to the prior reading position.
A newer head is announced without replacing the displayed revision or entry.

```sh
uv run --python 3.15 --script cli/tests/formation_history_acceptance.py --binary /path/to/wingman-formation --report-directory /tmp/wingman-formation-history
```

This installed-client journey uses the web lifecycle handlers over HTTPS. It
covers repeated test/fix rounds, exact attachment hashes, immutable corrections,
revision-pinned pages, reference failures, new-entry observation, separate stop
request/confirmation, successor navigation and terminal Blocked. Both scripts
record read-only request traces and check terminal restoration.


Reports presents daily Done buckets and current status counts with exact numeric
values. Up/Down or the wheel selects a row; Enter or clicking it opens the
snapshot-bound board. Esc returns to the report. `/` edits participant and UTC
date filters. Commander provides service-local totals and its published Project,
report and board drill-downs. Explicit Refresh captures a fresh snapshot.

```sh
uv run --python 3.15 --script cli/tests/formation_report_acceptance.py --binary /path/to/wingman-formation --report-directory /tmp/wingman-formation-report
```

This fixture journey compares keyboard and pointer Task IDs, retains report
snapshots after a Task changes, covers empty completion windows and median time,
and checks Commander totals, measured zeroes and delayed input. It does not
qualify actual service/remote access or the complete terminal release checks.


On Formation Config, `e` edits dispatch concurrency, `v` reviews the target and
changed key, and `a` applies. A conflict keeps the draft and requires review of
the current revision. An uncertain or pending response exposes Retry same command;
`a` then preserves the original endpoint, body, precondition and key. Apply is
complete only after the accepted revision and value are read back. `r` retries
readback. Leaving an unsubmitted edit offers Discard or Esc to return to it.
Secrets remain configured/unset indicators.

```sh
uv run --python 3.15 --script cli/tests/formation_config_acceptance.py --binary /path/to/wingman-formation --report-directory /tmp/wingman-formation-config
```

This uses the browser Config handlers over HTTPS to qualify conflicts, uncertain
writes, stale/wrong-target readback, missing preconditions, dirty departure and
terminal restoration. A conflict involving the running webapp and actual service
still belongs to live integration acceptance.


Formation's terminal release check runs at 80 by 24 and 160 by 48 against
10,000 server-side Tasks. It measures input latency under 500 ms API delay and
30-second idle output, sweeps lane pages beyond the cursor-history bound, and
covers all six themes at four color depths, attached tmux, suspend/resume,
connection recovery and shell restoration on handled failure or termination.
It uses the browser response handlers without any webapp running.

```sh
uv run --python 3.15 --script cli/tests/formation_terminal_release.py --binary /path/to/wingman-formation --report-directory /tmp/wingman-formation-release
uv run --python 3.15 --script cli/tests/formation_suspend_acceptance.py --binary /path/to/wingman-formation --report-directory /tmp/wingman-formation-suspend
```

The smaller suspend regression checks resize with an active asynchronous input
reader, external SIGTSTP and Ctrl-Z at both widths. Its optional `--base` and
`--ca-file` arguments let a separately installed client exercise that same
controlled fixture from another computer. Buran's native macOS build passed it
through verified HTTPS; that is separate from real Formation-service acceptance.

For actual Formation integration, set `WINGMAN_TEST_DATABASE_URL` to a disposable
PostgreSQL administrator DSN and use the backend workspace:

```sh
uv run --project backend --all-packages --with pexpect --with pyte python cli/tests/formation_live_acceptance.py --binary /path/to/wingman-formation
```

The command builds Formation web, creates its own database and TLS services, and
runs a real six-turn OpenCode Task across two isolated Hangar namespaces on one
physical host. With the webapps still stopped, the installed client reads the
Project, immutable handoffs, historical Task revision, Reports and Commander.
It then starts Formation web to compare the same report snapshot and Task IDs,
and exercises a Config conflict between the two actual clients. It verifies
readback, restores the setting and records request traces and terminal captures.
Owned resources are closed on completion or failure.

Optional `--remote-host USER@HOST --remote-binary /absolute/native/binary` repeats
the real-service reader on Buran using its existing `/opt/homebrew/bin/uv` and
Python 3.15. Install the native Formation binary there first. The driver copies
only Python test files and the public CA, uses a loopback-only SSH reverse forward,
and retrieves its captures. It needs no backend packages or other client binary
on the remote host. This qualifies the client on another computer; it does not
deploy a second physical Hangar runtime. See
`DIRECTIVES/AUDITS/FORMATION_CLI_ACCEPTANCE.md` for the recorded qualification.

The complete deployment journey runs all six clients against separately installed
service wheels. From the repository root:

```sh
uv run --project backend --all-packages --with pexpect --with pyte python cli/tests/final_client_acceptance.py --binary-directory /path/to/installed/bin --service-environments /path/to/isolated-services
```

The service-environment directory contains independent `hangar`, `formation`,
`file_store` and `database` environments, plus their `installation.json` evidence
manifest. The recorded final run used
`/srv/build/wingman-implementation/final-isolated-p94yxjcr`. The command creates
and removes its own database, service processes, provider threads and browser
contexts. It reads exact Task/Conversation/file records, compares web/CLI report
snapshots, tests Config conflict/readback and checks independent web operation.
It reserves browser ports before starting the APIs and proxies.

Add `--remote-host USER@HOST`, `--remote-hangar-binary PATH` and
`--remote-file-store-binary PATH` for native remote terminal reads. Add paired
`--remote-node PATH --remote-browser PATH` for each standalone remote webapp,
including reversible Config changes. These checks use the host's existing tools
and verified HTTPS through loopback-only SSH reverse forwards. The service
readers need no Wingman backend package on the remote host. Qualification on
Buran and the 466-backend/131-browser/87-Rust final results are recorded in the
final acceptance ledger; the separate packaged-install checks also passed.
