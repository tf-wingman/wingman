# Operation guide

See `README.md` at the repository root for the product overview and architecture.
This guide covers configuration, daily use and operational details.

## Deployment and startup

The user checks out this codebase at any chosen location. uv prepares its Python
3.15.2+ environment; Python runs the server directly.

```sh
uv sync --project backend
npm --prefix frontend ci
npm --prefix frontend run build
# Edit config/examples/node.example.json and network.example.json for your deployment,
# then save private copies at chosen locations and set every path explicitly.
source backend/.venv/bin/activate
python -m wingman --config <node-config>
```

`WINGMAN_CONFIG` can explicitly select the node configuration instead of the CLI
argument. No configuration, a missing network file, or an incomplete/invalid
configuration prevents startup before runtime directories are created.

Paths resolve relative to the configuration file, independently of the shell's
working directory. The node requires explicit `database`, `lock_file`, `files`,
`tmp`, `logs`, `workspace`, `coordinator_workspace`, `runtime_dir`,
`memory_database` and `network_file` settings. The example uses ignored checkout-local storage for
server state; these are configurable choices, not runtime defaults.

The configured project workspace contains only one directory per project.
Project source, specifications, notes, dependencies, development environments,
builds and runtime files belong inside that project's repository. Tasks sharing
a project on a node share its working directory. There is no implicit repository
clone or cross-host file synchronization. Wingman's working directory must be
outside the project workspace, normally in configured service-owned file storage.

`runtime_dir` holds isolated per-actor, per-profile provider session files.
`memory_database` holds learned facts and experiences separately from the node
journal. Runtime profiles define commands, models, effort and environment
credential bindings. Optional `secret_file` supplies referenced values such as
`OPENAI_API_KEY`; personal desktop authentication is never copied.
Keep these machine-specific settings in ignored private configuration.
Machine-specific forbidden locations belong in `excluded_paths`; these values
are passed to agent instructions without reading or resolving the excluded paths.

## Agent library and selections

Export defaults before starting the node:

```sh
python -m wingman --export-library <new-private-directory>
```

Set `library` in node JSON to that directory. Omitting it uses the shipped
catalogs. A custom library must contain all four catalogs; invalid references or
missing instruction/skill files fail startup before runtime storage is created.

- `agents.json`: templates (role, instruction file, optional soul file), named
  agents, scope, default runtime/capabilities/memories, `allow` grants and lineup
  references (`coordinator`, `lead`, `worker`, `reviewers`). `direct_template` and
  `direct_capabilities` customize owned Worker execution outside task workflows.
- `capabilities.json`: bundles of built-in tool names, skill IDs and HTTP MCP
  server IDs. `skills` maps IDs to Markdown paths. `mcp` maps IDs to `url` and
  optional `headers_env` mappings from header names to private credential keys.
  Streamable HTTP JSON/SSE responses are supported; tool lists must fit one page.
- `runtimes.json`: named profiles with `backend` (`codex` or `opencode`),
  `command`, `model`, `effort` and `env` mappings from process variables to private
  credential keys. OpenCode model names use its `openai/` provider prefix
  automatically. Add adapter code only when supporting a new coding runtime.
- `memory.json`: named collections with `scope` of `agent`, `project` or
  `organization`. Project scope requires a task's project context.

Catalog edits require restart. In web chat, select an agent, choose its runtime
and open Agent configuration to save capability and memory defaults. These are
bounded by that agent's grants and take effect for new conversations. The
`wm_configure` tool provides the same choice to an agent. A started conversation
retains its runtime and component selection; start a new chat to change them.
Role names and instructions are editable without changing Python or Formation.
Old configuration fields and old assistant endpoints are not accepted.

## Federation

Every node has a copy of the shared network JSON file. It defines `network_id`,
the central `task_url`, and the complete `nodes` list, each containing a unique
`node_id`, `host_name`, and `url`. Local configuration selects this node's ID,
listen interface and port. Optional `master_node_id` selects the Master;
node entries with `enabled: false` remain declared but are not contacted. Each
node ID must exist in the network file, and the local listen port must match
its advertised URL. A one-node list is an explicit standalone network.
Authentication remains deferred.

For a node reachable at two addresses, add `fallback_url` to its entry. Both
URLs must use the node's listen port and reach the same running instance.

```json
{
  "node_id": "node-a",
  "host_name": "node-a",
  "url": "http://127.0.0.1:57261",
  "fallback_url": "http://127.0.0.2:57261"
}
```

Set the node's `bind` to `0.0.0.0` to accept connections on all IPv4 interfaces
on a trusted network. Peers probe the primary first and use the alternate
after a failed probe. They prefer the primary again when it responds. Requests
during a link change can fail until the next successful probe. The shared
Tasks server uses its own `task_url`. Upgrade all nodes before adding
`fallback_url` to the shared configuration.

Membership, identities and endpoints are loaded from the network file at startup.
Change the file on participating nodes and restart them to apply network changes.
The web interface displays network settings and can adjust local agent capacity.
It cannot silently rewrite federation membership in one node's local settings.

The example uses http://127.0.0.1:57261 for chat and
http://127.0.0.1:57262 for Tasks. Both listen ports are explicitly configured.
`/health` reports membership, leader, capacity and task-service connectivity.

## Partitions and recovery

Every mutually reachable membership view can elect its own leader, including an
isolated node. A configured Master has priority when reachable; Wingman and task
scheduling stay exclusively on that Master. Lead remains available locally. Nodes vote for a deterministic candidate in the same view and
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
python -m pytest backend/tests -q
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
Wingman Tasks owns its own service manager in its separate checkout. Service definitions invoke Python directly with `--config`;
logs use the configured `logs` directory. launchd/systemd definition locations are
explicit arguments, with no presumed account or checkout paths. The manager only
operates on the local host. Check `/health` after startup; registration is not readiness.

## Shared records and attachments

Agents use `wm_documents` for non-project notes and `wm_files` for shared managed
attachments in Tasks. Project specifications and artifacts stay in the project
repository. Tool callbacks bind the actor and document version; file uploads
accept only relative files within the agent's own working directory and reject
traversal, excluded paths and symlinks. No raw database access is given to agents.

## Project layout and component workflows

This repository is one independent project. `backend/` owns its Python manifest,
lockfile, installable `src/` package and tests. `frontend/` owns its JavaScript,
styles, HTML, native Node build/check/test commands and lockfile. There is no
shared parent manifest or sibling-source import. Future components belong inside
this project only when needed.

```sh
uv sync --project backend --locked
source backend/.venv/bin/activate
python -m pytest backend/tests -q
npm --prefix frontend ci
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

The frontend is built at deployment time; Node is not needed by the running
Python server. `node frontend/tools.mjs build --out-dir <assets-directory>`
selects another build destination. The server requires an explicit `frontend`
path pointing to built assets, validated before storage is created. Configuration
examples live in `config/examples/`; their paths resolve relative to those files,
so adjust paths when saving your deployment's configuration elsewhere.
`storage/` remains ignored at the project root.

Project boundaries and storage decisions are recorded in
`DIRECTIVES/SPECS/LAYOUT.md`. Build, package, independent CI and draft-release
procedures live in `DIRECTIVES/RUNBOOKS/DEPLOYMENT.md`. The project owns its own
`.github/workflows/` and does not require the other project's checkout.

## Direct threads and messaging

Open the web app to talk with local Lead or the Master's Wingman. Choose OpenCode
or Codex before a new conversation starts. Lead can create a new Worker, search
owned threads by title/content and continue an identified Worker. The Worker
list in the web app reopens those same durable threads. Runtime choice locks
when a session starts. Default models and role behavior are in
`DIRECTIVES/SPECS/AGENTS_AND_INTERFACES.md`.

Configure optional `interfaces` in private node JSON. Each entry has a unique
`name`, `platform` (`telegram`/`discord`), `agent` (`Wingman`/`Lead`), `token_key`
and `allowlist_key`; Discord also requires `guilds_key`. These keys reference
`secret_file`, a private key=value file. Allowlists are comma-separated usernames
(with optional @ prefixes); guild allowlists contain IDs. Put Wingman bot entries
only on the Master and host-specific Lead bot entries on each node. Never commit
actual names, identifiers or credentials. `/health` reports adapter connectivity.

Telegram is direct-chat text only. Discord responds in DMs or when mentioned in
an allowed private guild. For unmentioned messages in a room with exactly one
Wingman bot, set `discord_bot_ids` in every node's shared network configuration
to the complete set of Discord bot user IDs for Wingman and every Lead. An empty
list preserves mention-only guild behavior. Enable Message Content Intent for
each Discord application before setting this list and restarting nodes.
Unrelated Discord bots do not count. A mention of another registered Wingman bot
suppresses implicit routing; explicit mentions of this bot still work in shared
rooms. The user and guild allowlists, DM routing and durable delivery are unchanged.
Membership failures/timeouts require a mention instead of guessing. Private
threads also check thread membership unless another bot has Manage Threads.
Bots with Administrator can see every ordinary private channel; use scoped roles
and channel visibility overrides if each channel should have a different sole bot.
Gateway resume restores Discord readiness so queued replies can continue.

Use `@here` followed by any request to engage all registered Wingman bots that can
access the channel. Each replies independently through its own bot. The message
must be a real Discord mass mention from an allowed user in an allowed guild;
plain/escaped/code-quoted text and `@everyone` alone do not broadcast. Existing
individual mentions, sole-bot routing and DMs continue to work. The request is
handled normally by each agent; `@here` only changes which bots engage.

The database stores context and reply routing across
both surfaces for the same configured human. `/new opencode-worker <text>` or
`/new codex-worker <text>` starts a fresh surface conversation using a granted
runtime profile ID. To change only a Worker,
ask Lead for a new thread using the desired runtime. No voice features are enabled.
