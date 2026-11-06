# Two-host deployment evidence — November 5, 2026

The later automatic reconnection repair is recorded in HOST-RECOVERY.md. It supersedes the
manual-restart recovery limitation at the end of this historical deployment record.

The user requested use of the remote worker for compute-heavy work.
This infrastructure change was deployed while Wingman had zero queued/running jobs. No product
source/directives/tickets were edited, no product was created, and no product agents were messaged.

## Observed remote capacity and identity

- Strict SSH succeeded using the existing trusted key at the configured address.
  Host-key verification remained enabled.
- The remote Linux worker had available CPU, memory and storage. Its Codex CLI
  was already authenticated using its own ChatGPT login.
- Infrastructure deployed only under its authorized checkout. uv created the project
  environment using existing user-managed CPython 3.15.2. Existing remote research was preserved.
- Verified no remote .secret and no remote controller SQLite database. No Codex auth was copied.

## Verification

- Full suite: 23 passed on Mac in 2.30 seconds and on the remote worker in 2.20 seconds. Both report
  the existing Starlette/httpx deprecation warning. Seven additional tests cover placement,
  per-host capacity/Butler reservation, offline queues, remote workspace routing, host-scoped
  callbacks, migration preserving thread IDs, and mirror/SSH path validation.
- Real ephemeral remote smoke: app-server command/exec returned Linux,
  /tmp/wingman/ssh-codex-smoke, and WINGMAN_SSH_MIRROR_OK from the mirrored fixture file.
  Default model gpt-6.1-sol called the test dynamic tool exactly once and completed successfully.
  The smoke uses its own temporary root and does not create an actual Wingman project/actor.
- After disconnect, no smoke launcher remained and its runner lock could be acquired again.
- Live launchd restart succeeded. /health reports both coordinator and worker online, capacities
  two/six with the worker as the default project host, Telegram online with a fresh poll timestamp, and
  zero queued/active jobs. The remote production launcher is actually running over owned SSH.
- Before/after registry comparison preserved all 12 agent thread IDs, two completed project
  identities/statuses, and six accepted tickets with their evidence unchanged. All existing
  agents retain Mac placement. Product processes and their start times were unchanged;
  both product HTTP endpoints return 200.
- Tracker visually verified: coordinator ready / two slots, worker ready / six slots, new projects
  default to the worker, existing projects explicitly labelled Mac. Screenshot:
  runtime/two-host-tracker.png. Machine-readable receipt:
  runtime/two-host-verification.json.

## Operating boundaries

New project teams perform implementation, builds and tests on the remote worker. Butler, ProjectMaster,
Telegram polling and canonical tracker state remain on Mac. Existing pilots were not migrated.
Remote tool requests return over SSH to the single authoritative coordinator; directives/room
history are mirrored before remote turns and following relevant tool calls. Failed mirroring
does not roll back a committed tool mutation; it records an explicit warning for recovery.

An unavailable remote host holds queued work rather than shifting it to Mac. In-flight transport
failure is surfaced and escalated for bounded recovery; reconnect requires service restart after
repair. Remote app previews need explicit, product-specific SSH forwarding, documented in the
operations runbook and remote agent instructions. No automatic remote publication/tunnel exists.
