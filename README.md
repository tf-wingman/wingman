# Wingman

Each checkout runs an independent node with a local Codex runtime and a simple
web chat with Butler. Nodes in a configured network elect a leader. Any node's
chat routes to that leader's Butler; the leader dispatches work to the other
nodes over HTTP. Workers execute on their own host.

Project and task management belongs to the separate **Wingman Tasks** service.
Wingman holds only conversation history, election metadata and local execution
journals. Tasks, assignments, leases, progress and acceptance evidence are
canonical SQLite records in the task service. Agent identities are
`agent-name@host-name`, and every task mutation records its actor.

## Deployment and startup

The user checks out this codebase at any chosen location. uv prepares its Python
3.15.2+ environment; Python runs the server directly.

```sh
uv sync
cp node.example.json node.local.json
cp network.example.json network.local.json
# Edit node.local.json, including network_file, and network.local.json.
source .venv/bin/activate
python -m wingman --config node.local.json
```

`WINGMAN_CONFIG` can explicitly select the node configuration instead of the CLI
argument. No configuration, a missing network file, or an incomplete/invalid
configuration prevents startup before runtime directories are created.

Paths resolve relative to the configuration file, independently of the shell's
working directory. The node requires explicit `database`, `lock_file`, `files`,
`tmp`, `logs`, `workspace`, `butler_workspace`, `codex_home`, `codex_bin`, and
`network_file` settings. The example uses ignored checkout-local storage for
server state; these are configurable choices, not runtime defaults.

The configured project workspace contains only one directory per project.
Project source, specifications, notes, dependencies, development environments,
builds and runtime files belong inside that project's repository. Tasks sharing
a project on a node share its working directory. There is no implicit repository
clone or cross-host file synchronization. Butler's working directory must be
outside the project workspace, normally in configured service-owned file storage.

`codex_home` selects the host's Codex configuration/session storage explicitly;
it must be provisioned for the selected runtime. Credentials are not copied by
Wingman. The app-server inherits that configured home and temporary directory.
Machine-specific forbidden locations belong in `excluded_paths`; these values
are passed to agent instructions without reading or resolving the excluded paths.

## Federation

Every node has a copy of the shared network JSON file. It defines `network_id`,
the central `task_url`, and the complete `nodes` list, each containing a unique
`node_id`, `host_name`, and `url`. Local configuration selects this node's ID,
listen interface and port. That ID must exist in the network file and its listen
port must match its advertised URL. A one-node list is an explicit standalone
network. Authentication remains deferred.

Membership, identities and endpoints are loaded from the network file at startup.
Change the file on participating nodes and restart them to apply network changes.
The web interface displays network settings and can adjust local agent capacity.
It cannot silently rewrite federation membership in one node's local settings.

The example uses http://127.0.0.1:57261 for chat and
http://127.0.0.1:57262 for Tasks. Both listen ports are explicitly configured.
`/health` reports membership, leader, capacity and task-service connectivity.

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
python -m pytest -q
```

Tests cover partition/rejoin elections, durable votes, leader chat routing,
duplicate request suppression, local execution, identity binding, lease-loss
cancellation, settings and conversation-event synchronization. These tests do not
substitute for deployment validation on real hosts.

## Local service supervisor

Prepare the environment first, then invoke the manager with Python. Supply the
instance configuration and the operating system's user-service definition directory:

```sh
python scripts/service.py start --config <node-config> --unit-dir <user-service-directory>
python scripts/service.py status
python scripts/service.py restart --config <node-config> --unit-dir <user-service-directory>
python scripts/service.py stop
```

The interpreter defaults to the Python running the manager, or use `--python`.
For Tasks use its interpreter and `--source <tasks-checkout> --module wingman_tasks`
with its server config. Service definitions invoke Python directly with `--config`;
logs use the configured `logs` directory. launchd/systemd definition locations are
explicit arguments, with no presumed account or checkout paths. The manager only
operates on the local host. Check `/health` after startup; registration is not readiness.

## Shared records and attachments

Agents use `wm_documents` for non-project notes and `wm_files` for shared managed
attachments in Tasks. Project specifications and artifacts stay in the project
repository. Tool callbacks bind the actor and document version; file uploads
accept only relative files within the agent's own working directory and reject
traversal, excluded paths and symlinks. No raw database access is given to agents.
