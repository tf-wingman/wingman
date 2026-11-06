# Local operations

## Install and start

Use `uv sync --locked` in the main checkout. To use direnv, copy `.envrc.example`
to the ignored `.envrc` and allow it. No global Python or Node installation is changed.
The production service runs `python -m wingman`, binds loopback port 4520 and acquires
an exclusive filesystem lock in ProjectTracker/service.lock. A second poller is refused.

`uv run python scripts/service.py start` loads io.wingman.newman into the current macOS
launchd GUI session and keeps it running across process failures. The plist and logs stay
under the ignored `runtime/` directory. Start regenerates the plist for the current
checkout path. It does not install a login item.
After logout/reboot, run start again. `status`, `stop`, and `restart` manage only this label.
The controller waits until launchd removes the old job before loading a replacement, and
start/restart report ready after HTTP, Telegram and the coordinator are online. Unavailable
optional workers are listed and retried in the background.

## State and observability

- http://127.0.0.1:4520 — read-only tracker; projects, tickets/comments/evidence, rooms,
  agents/last messages/inbox state, questions and versioned directives.
- /health — Codex/Telegram readiness, errors, heartbeat, queue size, selected model.
- /api/state — durable registry snapshot. /api/tickets/{id} includes comments.
- ~/neuralForge/wingman/ProjectTracker/wingman.sqlite3 — authoritative SQLite WAL database.
- ~/neuralForge/wingman/Communication/Room{1,2}/messages.md — rebuildable history mirrors.
- ~/neuralForge/wingman/{slug}/DIRECTIVES — versioned shared product knowledge.
- runtime/service-error.log — HTTP/runtime diagnostics, no bot credential logging.

## Recovery

Stop the service cleanly before copying the SQLite database; use SQLite's backup API for
online snapshots. Keep WAL and SHM beside the database. Never open it on a network filesystem.
Startup recovers interrupted inbox jobs up to three attempts, warning agents to inspect existing
state before repeating operations. Arbitrary shell changes cannot be guaranteed exactly once.
Failed jobs remain visible and notify ProjectMaster. A project master may send the responsible
agent a new durable message with recovery instructions through normal organization tools.

Dynamic tool invocations commit their results with state changes by provider call ID.
Document/room mirrors rebuild from committed rows. Document writes require optimistic versions.
A runtime crash during sendMessage leaves an uncertain outbox row; Telegram has no idempotency
token, so the service does not blindly resend. Butler must reconcile with the next actual human
conversation. Read-only tracker inspection is allowed; direct database edits are not a direction channel.
Explicit 429 rejections stay pending until Telegram's retry deadline, and successful sends are
paced. Other explicit API rejections are failed, distinct from uncertain network outcomes.

Codex process exit sets runtime offline and exposes the error. Restart the Wingman service to
resume durable conversations/jobs after repairing the underlying issue. Startup errors are visible
in /health while Telegram ingress remains durably queued. No automatic provider mutation replay
is attempted on an acknowledgment timeout in a running service.

## Configuration

Ignored `.secret` holds TELEGRAM_BOT_TOKEN. Keep mode 0600. The sole Telegram operator is
fixed by `TELEGRAM_OPERATOR` in `wingman/config.py`; environment overrides cannot change it.
The token is used only by the Telegram adapter, excluded from child-process environment and
never included in agent prompts. Initial private-message username validation binds numeric user ID.
Other-account update contents are discarded. On an approved operator change, the previous binding
and unsent messages are retired. The next private message from the new username binds its numeric ID.

Environment overrides: WINGMAN_ROOT, WINGMAN_PORT, WINGMAN_MODEL (otherwise each host's account default),
WINGMAN_REASONING_EFFORT (otherwise Codex chooses the effort),
WINGMAN_CONCURRENCY (default 8), WINGMAN_AUDIT_SECONDS (300), CODEX_BIN,
WINGMAN_HOSTS_FILE (default hosts.local.json in the checkout), WINGMAN_DEFAULT_PROJECT_HOST
(otherwise from the local host file, or mac for a local-only install),
WINGMAN_HOST_RETRY_SECONDS (5), WINGMAN_HOST_RETRY_MAX_SECONDS (60),
WINGMAN_HOST_HEARTBEAT_SECONDS (30).
WINGMAN_AGENTS=0 and WINGMAN_TELEGRAM=0 support isolated local preview/testing.
Codex config overrides disable inherited desktop MCP/plugins only for the owned runtime.
The user's on-disk Codex configuration is never modified. Built-in web search remains live.

## Fleet operation

`hosts.example.json` shows a two-slot coordinator and a six-slot SSH worker. Copy it to
`hosts.local.json` and set the actual SSH target, remote absolute paths and preferred project
host. Add further worker entries and optional alternate LAN addresses. Pin each address
to its host key; use `known_hosts_file` for a private fleet pin file when needed.
New projects use available fleet capacity, preferring the configured worker on ties.
Existing projects keep their host and persistent thread IDs.

Set the authorized OS `account` and a project `root` inside that user's real `~/workspace`
tree on every host. The controller DB can remain at its existing path; it is not an agent
workspace. Legacy source can be copied into the workspace while delivered services retain
their existing state and paths. See [fleet access rules](../SCOPES/FLEET.md).

Use a trusted SSH host key and the worker's own signed-in Codex. Configure the absolute paths
to its Python and launcher in the local file. No remote Telegram poller is started.
To sync infrastructure from the main checkout, set `WINGMAN_WORKER_TARGET` and
`WINGMAN_WORKER_CHECKOUT` locally to the actual SSH target and absolute checkout path:

```sh
git ls-files --cached --others --exclude-standard -z |
  rsync -az --from0 --files-from=- -e 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes' ./ "${WINGMAN_WORKER_TARGET:?}:${WINGMAN_WORKER_CHECKOUT:?}/"
PYTHONPATH=. uv run python scripts/smoke_codex.py --host linux-worker
uv run python scripts/service.py restart
```

Replace `linux-worker` with your configured host ID. Keep secrets and host details out of
tracked files: ignore rules only affect untracked paths.

Inspect `/health` hosts and the tracker host strip for readiness/placement. If the worker is
unreachable, its queued jobs stay queued, while local Butler/coordinator work can continue.
The coordinator retries the owned SSH/Codex connection after 5, 10, 20, 40 and then every 60
seconds until it succeeds. Startup failures also enter this loop. Each handshake has a 20-second
timeout in addition to SSH's 5-second TCP connect timeout. Strict host-key checks stay enabled.
No manual service restart is needed after SSH/Codex becomes available again. `/health` exposes
reconnecting, retry_attempts and next_retry_at; the tracker shows the next retry while offline.
The 30-second heartbeat checks the responding Codex process and its account status.
If a transport fails, the next attempt can use an alternate address of the same host.

CorporateFixer jobs and results go through Butler's private route. Butler routes by intent using
[its routing directive](../SPECS/BUTLER-ROUTING.md); the fixer can page through project tasks,
rooms and the active operator's Telegram history. It can directly intervene in authorized
team work using the dedicated job controls. Source and configuration changes go through
[maintenance](MAINTENANCE.md).
The silence fallback uses actual successful delivery time, queues at most one status update
per unanswered inbound message, and cancels a queued fallback if a normal reply arrives first.

Recovery closes the old owned connection, cancels its remaining job tasks, and requeues only
that host's interrupted claims with a warning to inspect durable state/files before repeating
side effects. Job execution retries stop at three attempts and escalate to ProjectMaster;
repeated SSH connection failures do not consume these attempts. Queued work resumes when the
replacement Codex server, account model and room mirror are ready. Other host sessions remain
untouched. Durable thread IDs are resumed and old callbacks cannot mutate the new session.
On a full coordinator restart, the ordinary interrupted-job recovery limit still applies.

`PYTHONPATH=. uv run python scripts/smoke_reconnect.py` deliberately drops only an isolated
temporary SSH transport, verifies automatic reconnection and a remote command, then cleans up.
It does not run product agents or alter the production host connection.

Remote product loopback URLs refer to the worker. Agents must document the host and a suitable
SSH port forward for coordinator previews, e.g. `ssh -N -L 4830:127.0.0.1:4830 "$WINGMAN_WORKER_TARGET"`.
Port forwarding is explicit and product-specific; the coordinator does not automatically expose
remote services. The existing Mac pilots still use ports 4810 and 4820 directly.

## Validation

`uv run pytest -q` exercises coordination transactions, replay, version conflicts, path escape
rejection, role/project isolation, dependency and file ownership, evidence gates, serialized claims,
parallel project work, restart recovery, Telegram authorization/correlation/uncertain sends, Unicode
limits and HTTP monitoring. `PYTHONPATH=. uv run python scripts/smoke_codex.py` verifies the live
installed app-server's dynamic-tool handshake in a separate ephemeral test conversation.

Production product requests and discovery answers must use the configured Telegram account.
The development agent is not Butler and must not directly steer product agents after activation.
Infrastructure repair is allowed; record its reason and avoid changing product decisions.
