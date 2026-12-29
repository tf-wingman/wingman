# ![Wingman — Self-hosted agent fleet](docs/media/wingman.svg)

**Wingman runs a team of AI agents on your own machines.** Give a task to one
agent or assign a tester and a fixer. When a test fails, the fixer gets the
original requirements, the submission and the findings. The tester then checks
the correction.

[Run locally](#run-wingman-locally) · [Task lifecycle](DIRECTIVES/SPECS/FORMATION_TASK_LIFECYCLE.md) · [Web apps](frontend/README.md) · [Terminal clients](cli/README.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/formation-dark.webp">
  <img src="docs/media/formation-light.webp" width="100%" alt="Formation board with 15 tasks across Queue, Work, Review, Rework, On hold and Closed. Plot the altitude trace is selected in Closed.">
</picture>

*In this sample project, a tester spotted a missing landing point in a flight
chart. The selected task moved to Closed after the tester verified the fix.*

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

- [Wingman specifications](DIRECTIVES/SPECS/INDEX.md)
- [Formation task lifecycle](DIRECTIVES/SPECS/FORMATION_TASK_LIFECYCLE.md)
