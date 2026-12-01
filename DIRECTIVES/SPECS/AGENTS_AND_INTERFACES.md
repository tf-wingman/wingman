# Agents and human interfaces

The human is Commander. The seven default roles apply across software, accounting,
legal, research and marketing work; technical expertise means the assignment's domain.
Actor IDs use the compact names below; display labels may include spaces.

| Role | Responsibility |
| --- | --- |
| Wingman | Overall objectives, organization-wide coordination, escalation and consolidated reporting to Commander |
| ProjectManager | Project delivery: assignments, dependencies, coverage, progress, blockers and handoffs |
| ProductManager | What to produce, for whom and why; scope, priorities and acceptance criteria |
| TechnicalManager | How to produce it correctly; domain methods, standards and substantive quality |
| Worker | Bounded execution, research, analysis, writing, challenge, independent review or synthesis |
| Operator | Fleet and execution reliability; authorized operational interventions, not source changes |
| Lead | Direct local partner for Commander, managing exclusively owned Workers outside the project workflow |

Wingman delegates project coordination to ProjectManager; they are separate roles.
ProductManager defines requirements and TechnicalManager defines the professional
approach. Neither replaces ProjectManager's delivery responsibility. Independent
review remains mandatory for canonical task acceptance. A review assignment is
Worker work as well; it must be independent of the producer.

These are responsibilities for assigned agent turns, not new always-running
supervisors. Existing scheduling executes ready tasks; an agent's completed turn
alone does not prove delivery or establish continuous project monitoring.

Seeker and Hunter are retired. Ego becomes Lead; Minion becomes the same Worker
role used for project execution, with separate ownership and direct conversation
storage. Lead cannot access project-owned Workers or unmanaged runtime threads.

These defaults live in `agents/defaults/`, not a Python role enum. Commander can
replace templates, role descriptions, optional soul documents, identities and
lineup references through the four-catalog library. Formation accepts any valid
agent actor name; Wingman validates it against the executing node's catalog.
Fleet nodes should use the same library. There is no legacy role/config/API
translation. Use `/api/chat` with an agent ID and `/api/workers` for owned threads.

New sessions select a named runtime profile (OpenCode ACP v1 or Codex app-server).
Runtime/model/effort, capabilities and memory selection are pinned per conversation.
Commander can save defaults through `/api/agents/{agent}/selection`; an agent with
`wm_configure` can select only within its grants. Changes apply to new conversations.
Changing a runtime adapter or attached tool schema requires a new conversation.
Each execution journals its resolved selection, instruction digest, tool names,
memory IDs and outcome. Credentials are referenced, never recorded in snapshots.

Bind each runtime thread ID to its original working directory in the node journal.
Resuming uses that binding even after runtime storage configuration changes;
new conversations use the new configuration. Never replace a thread merely
because resume fails, or silently recreate a missing original directory.
Lead instructions must describe the same bound directory used by its runtime.

| Roles | Model | Reasoning |
| --- | --- | --- |
| Wingman, ProjectManager, ProductManager, TechnicalManager | GPT 6.1 Sol | Medium |
| Operator | GPT 6.1 Sol | Medium |
| Lead, Worker | GPT 6.1 Terra | High |

A deployment can configure a Master node, which takes election priority when
reachable. Only that node runs Wingman and schedules canonical tasks. Partition
membership can still elect a local leader, but does not move Wingman away from
the configured Master. Without a configured Master, Wingman follows leadership.

Every task-agent turn receives both its current working directory and the
configured project root. Wingman's private working directory holds coordinator
state; it is not the project root or an inventory of repositories. For a named
existing project, Wingman checks the local project root and the matching
repository's instructions before asking for a location. Tasks records need not
already contain that repository. Register an existing repository using its
directory name as the project ID so task execution targets the same directory.

`wm_cluster` is an optional lookup, not a required step in an agent's workflow.
Its default result contains only reachable node names (node IDs). Agents can
request `details: true` for the coordination view and basic telemetry when useful.
It does not execute hardware probes or replace normal host diagnostic tools.
The scheduler uses the internal coordination view independently of this lookup.

Lead is available on every enabled node regardless of leadership or Tasks
availability. It talks directly to the human, bypassing Tasks and the planning/
worker infrastructure. Lead creates independent Worker threads. Worker creation requires and runs the complete initial task;
the harness assigns child request IDs independently of the parent input. Honor an
explicit new-thread request. For ambiguous continuation, search only owned
Workers and ask the human if the matching thread or intent remains unclear.
Never inspect/resume Wingman, planning, worker, repair, research, desktop or other
unmanaged runtime threads. The Worker registry, history and policy are durable
node-local SQLite records, separate from Wingman gossip. Only owned Worker IDs
can be resumed through Lead tools or the Worker API.

Telegram and Discord are text input/output surfaces, never context stores.
Wingman stores accepted input, conversation history, deduplication and delivery
progress in SQLite. Replies return through the same bot and channel as input.
The configured Telegram and Discord usernames all represent one human, sharing
conversation context per agent on a node. Platform histories are never fetched.
Telegram accepts private text messages only. Discord accepts DMs, or direct bot
mentions in configured private guild IDs. With a complete `discord_bot_ids`
registry in the shared network configuration, an unmentioned message also engages
the sole Wingman bot with access to that room, provided no other registered
Wingman bot is mentioned. Only these explicit bot IDs count; unrelated bots do
not affect routing. Resolve guild membership through REST and check channel
visibility, including private-thread membership unless the bot can manage threads.
Offline Wingman bots still count if they can access the room. Administrator bots
can access every ordinary private channel, regardless of its overrides.
Unknown membership or lookup failures require an explicit mention. An empty
registry preserves mention-only guild routing. This feature requires Message
Content Intent enabled in Discord; the client requests it when the registry is
nonempty. Ignore bot senders, non-whitelisted usernames and other guilds.
A real `@here` mention broadcasts to every registered Wingman bot with access to
that room, including when an individual bot is also mentioned. Require Discord's
mass-mention flag and an unescaped `@here` token outside code spans/fences;
`@everyone` alone does not broadcast. Skip sole-bot membership lookups for a
broadcast and remove its `@here` routing tokens from the agent request, preserving
code content. Each adapter retains its own durable deduplication and reply route.
Never enable voice or
Realtime audio. Username filtering is a temporary prototype gate, not strong
authentication; account renames require private configuration updates.

Private configuration maps each bot to a configured agent ID, references a token
key, username allowlist key and (Discord) guild-ID allowlist key in `secret_file`.
Never commit bot/user/server names, IDs, tokens, addresses or deployment paths.
Use process-only API credentials for isolated CLI runtimes; do not duplicate
personal desktop authentication. OpenCode callbacks use an ephemeral, token-bound
loopback MCP bridge exposing only that agent's tools. Its private port is local
IPC; deployed LAN services select configured ports in 57260–57270.

Messaging commands `/new opencode-worker <text>` and `/new codex-worker <text>` start a fresh
shared surface conversation with the selected runtime. Normal language can ask
Lead for a new Worker or continuation by ID/title. Web chat supports Lead/Wingman
selection, pre-start runtime choice, capability/memory defaults and owned Worker search/resume.

`wm_memory` searches or records sourced facts and experiences in selected
collections. Personal memory uses the stable actor identity, project memory
requires a project-bound task, and organization memory is explicitly shared.
Agent writes are unverified claims and never task acceptance evidence. Recent
records are included as context for any selected runtime. This store is local to
the node; federation does not replicate learned memory.

Capability bundles contain Wingman tools, Markdown skills and HTTP MCP servers.
MCP initialization, tool discovery/calls and session cleanup belong to the
capability layer, with credential values read from the private secret file or
environment. Selected tools are enforced at the callback boundary. Direct agents
retain owned-Worker isolation and cannot mutate canonical tasks through these
callbacks. Native CLI shell/filesystem tools remain controlled by the runtime;
capability selection does not establish an OS sandbox.

Reply delivery retries unsent chunks after failure/restart. A crash between
provider send and local acknowledgement can duplicate the last chunk: external
APIs do not offer a common exactly-once delivery transaction. Interrupted model
requests are retained for inspection and are never silently rerun as new turns.

Declare inactive fleet nodes with `enabled: false`; they are not probed. Validate
on the local node first, finish regression checks/docs, commit and push, then
update remote checkouts/configuration and enable fleet membership. Validate each
node's view, central Tasks access and pairwise reachability after rollout.
All actual paths, node identities and live evidence stay in ignored local files.
