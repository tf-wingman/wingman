# Deployment and releases

Run all commands from this project's own checkout. No sibling project is needed.

```sh
uv sync --project backend --locked
npm --prefix frontend ci
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
source backend/.venv/bin/activate
python -m pytest backend/tests -q
uv build --project backend
```

Use the schema examples in `config/examples/` to prepare private configuration
at chosen locations. Set every storage path and `frontend` explicitly. Build to
a different assets path using `node frontend/tools.mjs build --out-dir <path>`.
Relative configuration paths resolve from the configuration file, not this shell.
Save instance/network configuration and evidence only in ignored local files.

Start with `python -m wingman --config <config>` or use this project's own
`python scripts/service.py start --config <config> --unit-dir <user-service-dir>`.
The supervisor runs the prepared Python directly; uv is not in the runtime path.
Check `/health` and load the UI after startup. Stop/restart only this instance;
never overwrite unrelated supervisor definitions or product processes.

Before moving runtime storage, preserve the working-directory binding for each
owned runtime thread. OpenCode associates sessions with their original directory;
copying its data directory does not relocate sessions. Existing sessions retain
their bound working directory while new sessions use the new configuration.
Do not replace session IDs, erase history, or retry failed user turns automatically
as part of a storage move. This four-pillar version has no compatibility layer
for older role/configuration/session layouts. Keep older deployment state backed
up and use a fresh node journal and runtime directory when upgrading from those
layouts. Formation's existing schema migration remains independent.

## Verification and packaging

`ci.yml` tests this project alone on Linux and macOS, checks/builds its frontend,
builds the backend wheel from its source archive, installs that wheel into a fresh
environment with the exported locked production constraints, and runs
`scripts/smoke_package.py` with explicit assets and disposable state. The smoke
check starts Python outside the checkout, verifies config is required, serves
the configured frontend, and exercises restart. Deployable artifacts include the
wheel, source archive, frontend build, API contract and production requirements.

A component manifest describes dependencies; an instance configuration describes
runtime paths. Neither a wheel nor a frontend archive embeds private deployment
paths, credentials or live state. Production operators can create an environment
with uv and install the wheel with its published `runtime-requirements.txt`
constraints, unpack frontend assets at a chosen location, and supply config.

The `Draft release` workflow is manually dispatched for an existing `v<version>`
tag matching `backend/pyproject.toml`. It reruns this project's verification and
creates a GitHub **draft** with artifacts and SHA-256 checksums. Review and publish
the draft deliberately. There is no automatic runtime deployment, remote-host
restart, registry publish or requirement to release the other project together.

For an installed-wheel check, use that environment's Python:

```sh
python scripts/smoke_package.py --assets <built-assets> --scratch <disposable-directory>
```

Rollback requires a matching backend/asset release and any database restoration
required by its schema. Preserve consistent backups and verify records/files
before declaring a rollout complete. Storage is never tracked in Git.
