# ![Wingman — Self-hosted agent fleet](docs/media/wingman.svg)

**Wingman runs a team of AI agents on your own machines.** Give one agent a
task or bring in a tester and a fixer. Trace each decision back to the brief,
the conversation and the files under review.

[Run locally](#run-wingman-locally) · [Task flow](DIRECTIVES/SPECS/FORMATION_TASK_LIFECYCLE.md) · [Web apps](frontend/README.md) · [CLI](cli/README.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/formation-dark.webp">
  <img src="docs/media/formation-light.webp" width="100%" alt="Formation board with 15 tasks across Queue, Work, Review, Rework, On hold and Closed. Plot the altitude trace is selected in Closed.">
</picture>

*Flight AX27 · The first chart stops two minutes before landing. Follow the
selected task from the original submission to the verified fix.*

<details>
<summary><strong>Watch the demo</strong> · 36 s · Replay + MP4</summary>

![Atlas plots the flight. Vega spots a missing reading. Orion restores it and Vega checks all 15 readings. The corrected chart ends at zero metres.](docs/media/flight-ax27.webp)

This silent replay follows a review in Formation, Hangar and File Store.
The recording uses sample data and scripted agent actions.

**Download with sound** · 1080p · 7.7 MB<br>
https://github.com/tf-wingman/wingman/raw/main/docs/media/flight-ax27.mp4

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

Clone https://github.com/tf-wingman/wingman and open a Bash shell in the
checkout root. Run `nvm install` from `frontend/` so it reads the project’s
`.nvmrc`.

```bash
cd frontend
nvm install
cd ..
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
cd backend
WINGMAN_DATABASE_URL="$db" \
  .venv/bin/wingman-db migrate
cd ..
```

For a personal installation, give each service the same connection. This
creates private files in `~/.config/wingman/` by default and stops if a file
already exists. For separate runtime roles, follow the
[service grants guide](backend/README.md#service-roles).

```bash
(
  set -euC
  umask 077
  dir=~/.config
  dir=${XDG_CONFIG_HOME:-$dir}
  mkdir -p "$dir/wingman"
  cd "$dir/wingman"
  key=WINGMAN_DATABASE_URL
  for app in hangar \
    formation file-store
  do
    echo "$key=$db" \
      > "$app.env"
  done
)
```

### 3. Start the stack

```bash
systemctl --user daemon-reload
systemctl --user start \
  wingman.target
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

## Operations

<details>
<summary><strong>Run without systemd</strong></summary>

Run `scripts/setup-local` without `--systemd`, then create and migrate the
database as above. Skip the service environment files. Start each backend
and web app in its own terminal from the checkout root. Export
`WINGMAN_DATABASE_URL` in each backend shell.

For Hangar, start the backend in one terminal.

```bash
cd backend
source .venv/bin/activate
cfg=config/local/hangar.toml
wingman-hangar-server \
  --config "$cfg" \
  --allow-insecure-http
```

Start the web app in a second terminal.

```bash
cd frontend/apps/hangar
WINGMAN_LOCAL_WEB=1 \
  npm run dev -- \
  --port 58423 --strictPort
```

Repeat both commands with `formation` on web port `58424` and `file-store`
on web port `58413`, replacing each occurrence of `hangar`.

</details>

<details>
<summary><strong>Start at login, stop or update the stack</strong></summary>

- To start at login, run `systemctl --user enable wingman.target`.
- To stop all six services, run `systemctl --user stop wingman.target`.
  Wait for active agent turns to finish before stopping or restarting Hangar.
- Vite picks up frontend edits automatically. For a backend change, restart
  the affected service, for example `systemctl --user restart wingman-hangar.service`.

For an upgrade, stop the stack, back up PostgreSQL and pull the new code.
Run `scripts/setup-local` to refresh dependencies. If the schema changed,
export the migration owner’s `WINGMAN_DATABASE_URL`, run
`backend/.venv/bin/wingman-db migrate` and reapply any
[service grants](backend/README.md#service-roles). Start the stack with
`systemctl --user start wingman.target`.

</details>

<details>
<summary><strong>Configure LAN access and HTTPS</strong></summary>

The Config screens edit the TOML files in `backend/config/local/`. Match
each service’s `host`, `browser_origins` and `public_web_bases` to your
deployment. Set each app’s API base in `backend/config/local/web/<app>/config.js`.
A saved browser connection takes precedence, so update it in the connection
form as well.

The web units read `WINGMAN_WEB_HOST` and a comma-separated list of hostnames
in `WINGMAN_WEB_ALLOWED_HOSTS` from `~/.config/wingman/web.env` by default.
See the [backend transport settings](backend/README.md) and
[web deployment guide](frontend/README.md) for HTTPS and path prefixes.

</details>

---

[Specifications](DIRECTIVES/SPECS/INDEX.md) · [Task lifecycle](DIRECTIVES/SPECS/FORMATION_TASK_LIFECYCLE.md) · [MIT license](LICENSE)
