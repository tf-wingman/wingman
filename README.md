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

Clone the `main` branch and run these commands from the checkout. Install Python 3, uv,
PostgreSQL 18+, and Node.js LTS through nvm. The checkout selects Python and
Node versions in `backend/.python-version` and `frontend/.nvmrc`. Install and
authenticate OpenCode or Codex separately to run agent turns.

```bash
nvm use "$(cat frontend/.nvmrc)"
scripts/setup-local --systemd
```

Use `nvm install "$(cat frontend/.nvmrc)"` if that version is missing. Setup
installs locked dependencies and fills in missing files in
`backend/config/local/` from the tracked examples. The generated configs bind
to loopback and use HTTP for this single-machine setup. Edit the local
TOMLs to change service settings. The Config UI writes to the same files.

### Database and start

Create a PostgreSQL database named `wingman` and give your migration connection
ownership of it. Set `WINGMAN_DATABASE_URL` to that connection in your shell.
Then run:

```bash
backend/.venv/bin/wingman-db migrate
```

For each of `hangar`, `formation`, and `file-store`, put the service's
`WINGMAN_DATABASE_URL` in `~/.config/wingman/<service>.env` and restrict that file
to your login. For a personal single-machine install you can use the same
database connection in all three files. For separate runtime roles, follow the
[backend grant instructions](backend/README.md#service-roles).

```bash
systemctl --user daemon-reload
systemctl --user enable --now wingman.target
```

| Service | Webapp | API |
| --- | --- | --- |
| File Store | http://127.0.0.1:58413 | http://127.0.0.1:57412/api/v1 |
| Formation | http://127.0.0.1:58424 | http://127.0.0.1:57411/api/v1 |
| Hangar | http://127.0.0.1:58423 | http://127.0.0.1:57410/api/v1 |

Air Command connects to Wingman for coding sessions. Install it separately from
https://github.com/tf-wingman/air-command

Open the webapps directly. Each API has Swagger at `/api/v1/docs` and readiness
at `/health/ready`. See the [backend guide](backend/README.md) for chat setup
and the [terminal client guide](cli/README.md) for CLI connections.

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
