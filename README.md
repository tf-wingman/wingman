# Wingman

Each checkout runs an independent node with a local Codex runtime and a simple
web chat with Butler. Nodes in a configured network elect a leader. Any node's
chat routes to that leader's Butler; the leader dispatches work to the other
nodes over HTTP. Workers execute on their own host.

Project and task management belongs to the separate **Wingman Tasks** service.
Wingman holds only conversation history, election metadata and local execution
journals. Tasks, assignments, leases, progress and acceptance evidence are
canonical JSON records in the task service. Agent identities are
`agent-name@host-name`, and every task mutation records its actor.

## Run a standalone node

Install Python 3.15.2 or newer through uv and install/sign in to Codex on this
machine. No credentials need to be copied into Wingman.

```sh
uv sync
mkdir -p .local
cp node.example.json .local/node.json
uv run python -m wingman
```

Open http://127.0.0.1:57261 to chat. There is no authentication. Start Wingman
Tasks separately at http://127.0.0.1:57262 or configure its actual URL. Chat can
operate while the task service is unavailable; project/task operations require
that service.

Use `WINGMAN_CONFIG` to select another JSON configuration file. The default is
`.local/node.json`. Files under `.local/` are ignored. `root` defaults to
`~/workspace/wingman-data/node`, and `workspace` to `~/workspace/wingman-projects`.
Use a distinct local data root for every process. Codex threads run only in the
configured workspace; source and task-service data are separate.
Machine-specific paths that agents must never probe belong in the local
`excluded_paths` list, which is included in their runtime instructions without
reading or resolving those paths.

## Background services

```sh
uv run python scripts/service.py start
uv run python scripts/service.py status
uv run python scripts/service.py restart
uv run python scripts/service.py stop
```

The manager installs a user LaunchAgent on macOS or enables a user systemd unit
on Linux. Both restart the process after failure. On macOS the installed plist
also starts the service at login. On Linux, unattended startup before login
depends on the account's existing user-manager/linger configuration.

To manage a sibling task-service checkout, add `--source ../tasks --module
wingman_tasks`. That checkout needs its own `uv sync` first. Optional environment
overrides such as `WINGMAN_TASKS_BIND` and `WINGMAN_TASKS_ROOT` belong in that
checkout's ignored `.local/service.json` object. The service manager never
embeds credentials in tracked files. Check the configured `/health` endpoint
after a start or restart; registration alone does not prove readiness.

## Connect nodes

Give each node a unique `node_id`, set `host_name` to its actual hostname, and
choose the same `network_id`. Set `bind` to its private network interface and
`advertise_url` to an HTTP origin other nodes can reach. Configure every other
node's advertised URL in `peers`, and set `task_url` to the central task service.
Keep all real addresses, account names and paths in local configuration.

The web page's Network settings section can change membership, the advertised
URL, task URL and agent capacity. Bind address, port and identity changes require
editing the local configuration and restarting. Nodes announce their OS,
architecture, CPU count, memory, free disk and task capacity. `/health` shows
membership, votes, leader, active agents and task-service connectivity.

The default ports are **57261** (Wingman) and **57262** (Wingman Tasks), both in
IANA's unassigned Dynamic/Private range. They avoid registered service defaults;
check local listeners before deployment and override ports if necessary.
https://www.iana.org/assignments/service-names-port-numbers/service-names-port-numbers.xhtml

## Partitions and recovery

Every mutually reachable membership view can elect its own leader, including an
isolated node. Nodes vote for a deterministic candidate in the same view and
persist terms and votes. On reconnection they converge to one leader and exchange
conversation events without discarding the histories of former leaders.

This availability-first election is not Raft consensus. Multiple partitions can
have leaders simultaneously; incomplete or asymmetric connectivity may delay
agreement. See DIRECTIVES/SPECS/DISTRIBUTED.md for the contract and references.

Canonical task work still requires the central task service. Claims have expiring
leases and fencing tokens; losing renewal stops local execution. An interrupted
worker's task requires explicit recovery and inspection before retry. Review
may leave reviewer-only checks pending. Completion requires passing evidence for
every criterion and test, accepted by a different actor. A completed agent turn
alone never marks a task done.

Tasks can designate a `reviewer` as an agent identity on another host. Wingman
routes review to that node, and only that identity can accept the task. Publish
artifact URLs and checksums in canonical evidence so the reviewer can inspect
source and rerun checks from its own workspace. If no reviewer is designated,
the runtime uses a different role on the assignee's host.

## Checks

```sh
uv run pytest -q
```

Tests cover partition/rejoin elections, durable votes, leader chat routing,
duplicate request suppression, local execution, identity binding, lease-loss
cancellation, settings and conversation-event synchronization. These tests do not
substitute for deployment validation on real hosts.
