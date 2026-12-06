# Wingman terminal clients

`wingman-file-store` is an independently installed, full-screen Rust client for
File Store. It browses immutable objects, attachment names and bounded text
previews; downloads verified originals; edits the service's preview limit; and
shows Commander totals and daily drill-downs. It connects directly to HTTPS.

## Install and connect

From this directory, with the stable Rust toolchain:

```sh
cargo install --path apps/file-store --locked
wingman-file-store --url https://files.cluster.example/api/v1 --ca-file /path/to/cluster-ca.pem
```

The endpoint may include a deployment path prefix. The client verifies the
certificate against host trust and any additional CA bundle, then checks the
service kind and API major before enabling operations. Help and version work
without a terminal. Normal operation requires interactive stdin and stdout.

Endpoint precedence is `--url`, `WINGMAN_FILE_STORE_URL`, then the selected local
profile. `--profile NAME` selects a profile; `--config PATH` selects another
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
