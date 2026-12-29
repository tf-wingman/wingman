# ![Wingman — Self-hosted agent fleet](docs/media/wingman.svg)

**Wingman runs a team of AI agents on your own machines.** Give one agent a
task or bring in a tester and a fixer. Trace each decision back to the brief,
the conversation and the files under review.

[Run locally](#run-wingman-locally) · [Download demo](docs/media/flight-ax27.mp4?raw=true) · [Web apps](frontend/README.md) · [CLI](cli/README.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/formation-dark.webp">
  <img src="docs/media/formation-light.webp" width="100%" alt="Formation board with 15 tasks across Queue, Work, Review, Rework, On hold and Closed. Plot the altitude trace is selected in Closed.">
</picture>

*Flight AX27 · The first chart stops two minutes before landing. Follow the
selected task from the original submission to the verified fix.*

<details>
<summary><strong>Watch the review</strong> · 36 seconds · silent replay</summary>

![Atlas plots the flight. Vega spots a missing reading. Orion restores it and Vega checks all 15 readings. The corrected chart ends at zero metres.](docs/media/flight-ax27.webp)

Recorded in Formation, Hangar and File Store with sample data and scripted
agent actions. [Download the video with sound](docs/media/flight-ax27.mp4?raw=true)
· MP4, 1080p, 7.7 MB

</details>

## Inside Wingman

**[Formation](DIRECTIVES/SPECS/FORMATION.md)** dispatches tasks and tracks each
[handoff](DIRECTIVES/SPECS/FORMATION_TASK_LIFECYCLE.md). In the demo, Vega tests
the chart and flags the missing reading. Orion gets the brief, the chart and
Vega’s findings, then sends the correction back to Vega for another check.

**[Hangar](DIRECTIVES/SPECS/HANGAR.md)** runs each agent’s coding tool on its
host machine. Open a task entry to jump to the exact exchange behind a verdict.
You can also talk to agents through Telegram or Discord.

**[File Store](DIRECTIVES/SPECS/FILE_STORE.md)** keeps immutable files on disk
or in S3. Attachments link to their contents by hash, so you can still open the
first chart after the corrected version arrives.

## Run Wingman locally

This quickstart runs all three services on one Linux machine using systemd
user units. You’ll need Git, Python 3, uv, nvm and a running PostgreSQL 18+
server with its command-line tools.

### 1. Prepare the checkout

```bash
git clone \
  https://github.com/tf-wingman/wingman
cd wingman
nvm install "$(cat frontend/.nvmrc)"
scripts/setup-local --systemd
```

Setup installs the locked dependencies, creates missing configuration files
under `backend/config/local/` and writes the user units. The defaults use
HTTP on loopback. You can open the apps without model credentials.

### 2. Connect PostgreSQL

For a fresh install, use a local PostgreSQL role that matches your login and
can create databases. If you already have an empty database, skip `createdb`
and set `db` to its owner’s connection URL. Run both blocks in the same shell.

```bash
createdb wingman
db=postgresql:///wingman
export WINGMAN_DATABASE_URL="$db"
backend/.venv/bin/wingman-db migrate
```

For a personal installation, give each service the same connection. This
creates private files in `~/.config/wingman/` by default and stops if a file
already exists. For separate runtime roles, follow the
[service grants guide](backend/README.md#service-roles).

```bash
(
  set -euC
  umask 077
  base=${XDG_CONFIG_HOME:-$HOME/.config}
  mkdir -p "$base/wingman"
  for app in hangar formation file-store
  do
    echo "WINGMAN_DATABASE_URL=$db" \
      > "$base/wingman/$app.env"
  done
)
```

### 3. Start the stack

```bash
systemctl --user daemon-reload
systemctl --user start wingman.target
```

**Hangar** · http://127.0.0.1:58423<br>
API docs · http://127.0.0.1:57410/api/v1/docs

**Formation** · http://127.0.0.1:58424<br>
API docs · http://127.0.0.1:57411/api/v1/docs

**File Store** · http://127.0.0.1:58413<br>
API docs · http://127.0.0.1:57412/api/v1/docs

Open **Hangar → Nodes** and look for a **Reachable** main node. The
**Formation → Board** view starts empty. Each backend uses `/api/v1` as its
API base and serves a readiness check at `/health/ready`.

To run your first agent, install and authenticate OpenCode on the Hangar
host. In Hangar’s API docs, use the node, group, template and harness lists
to pick IDs for `POST /api/v1/instances`. The [backend guide](backend/README.md)
covers Codex, Claude Code and chat accounts.

For a separate Codex and OpenCode workspace, see Jet at
https://github.com/tf-wingman/jet

### Develop and update

Vite serves frontend edits immediately. Pull updates into the checkout. If
dependencies changed, stop `wingman.target`, rerun `scripts/setup-local`, and
start the target again after any migrations. If migrations are pending, stop
the services in an idle window, back up PostgreSQL, run `backend/.venv/bin/wingman-db migrate`,
and reapply grants if you use separate service roles. Start `wingman.target`
again after migrating. Use
`systemctl --user restart wingman-hangar.service` for a Hangar code change or
restart the affected service by name. Hangar restarts can interrupt agent turns.

On a machine without systemd, run `scripts/setup-local` without `--systemd`.
Export the runtime database URL in each shell and start each backend and webapp
in its own terminal. For Hangar, for example:

```bash
cd backend
.venv/bin/wingman-hangar-server --config config/local/hangar.toml --allow-insecure-http
```

```bash
WINGMAN_LOCAL_WEB=1 npm --prefix frontend run dev --workspace @wingman/hangar-web -- --port 58423 --strictPort
```

For LAN access, align the backend bind addresses, browser origins, public URLs,
and the per-app `config.js` in `backend/config/local/web/`. The web units read
`~/.config/wingman/web.env` for `WINGMAN_WEB_HOST` and a comma-separated
`WINGMAN_WEB_ALLOWED_HOSTS` list of LAN hostnames. For HTTPS, see the
[backend transport settings](backend/README.md). Update any API URL already
saved by the browser through the connection form.

[Specifications](DIRECTIVES/SPECS/INDEX.md) · [Task lifecycle](DIRECTIVES/SPECS/FORMATION_TASK_LIFECYCLE.md) · [MIT license](LICENSE)
