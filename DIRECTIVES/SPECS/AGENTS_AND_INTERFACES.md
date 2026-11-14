# Agents and human interfaces

New sessions default to the OpenCode CLI (ACP v1). Codex app-server is an explicit
pre-start choice. Persist runtime/model/effort with session ownership; never
switch a started thread between runtimes. Preserve existing Codex threads.

Bind each runtime thread ID to its original working directory in the node journal.
Resuming uses that binding even after runtime storage configuration changes;
new conversations use the new configuration. Never replace a thread merely
because resume fails, or silently recreate a missing original directory.
Ego instructions must describe the same bound directory used by its runtime.

| Roles | Model | Reasoning |
| --- | --- | --- |
| Butler, ProductMaster, TechMaster | GPT 6.1 Sol | Medium |
| CorporateFixer, Seeker, Hunter | GPT 6.1 Sol | High |
| Ego, Minion, Worker and other roles | GPT 6.1 Terra | High |

A deployment can configure a Master node, which takes election priority when
reachable. Only that node runs Butler and schedules canonical tasks. Partition
membership can still elect a local leader, but does not move Butler away from
the configured Master. Without a configured Master, Butler follows leadership.

Every task-agent turn receives both its current working directory and the
configured project root. Butler's private working directory holds coordinator
state; it is not the project root or an inventory of repositories. For a named
existing project, Butler checks the local project root and the matching
repository's instructions before asking for a location. Tasks records need not
already contain that repository. Register an existing repository using its
directory name as the project ID so task execution targets the same directory.

`wm_cluster` is an optional lookup, not a required step in an agent's workflow.
Its default result contains only reachable node names (node IDs). Agents can
request `details: true` for the coordination view and basic telemetry when useful.
It does not execute hardware probes or replace normal host diagnostic tools.
The scheduler uses the internal coordination view independently of this lookup.
Butler can use native runtime tools for authorized read-only operations, including
SSH to configured fleet hosts under the same account using existing access.
This does not permit bypassing task dispatch by launching agent runtimes over SSH.
Omitted metadata fields do not establish that requested information is unavailable;
an incomplete lookup calls for investigation, with actual errors reported if blocked.

Ego is available on every enabled node regardless of leadership or Tasks
availability. It talks directly to the human, bypassing Tasks and the planning/
worker infrastructure. Ego creates independent Minion coding threads. Ego creation requires and runs the complete initial task;
the harness assigns child request IDs independently of the parent input. Honor an
explicit new-thread request. For ambiguous continuation, search only owned
Minions and ask the human if the matching thread or intent remains unclear.
Never inspect/resume Butler, planning, worker, repair, research, desktop or other
unmanaged runtime threads. The Minion registry, history and policy are durable
node-local SQLite records, separate from Butler gossip. Only owned Minion IDs
can be resumed through Ego tools or the Minion API.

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

Private configuration maps each bot to Butler or local Ego, references a token
key, username allowlist key and (Discord) guild-ID allowlist key in `secret_file`.
Never commit bot/user/server names, IDs, tokens, addresses or deployment paths.
Use process-only API credentials for isolated CLI runtimes; do not duplicate
personal desktop authentication. OpenCode callbacks use an ephemeral, token-bound
loopback MCP bridge exposing only that agent's tools. Its private port is local
IPC; deployed LAN services select configured ports in 57260–57270.

Messaging commands `/new opencode <text>` and `/new codex <text>` start a fresh
shared surface conversation with the selected runtime. Normal language can ask
Ego for a new Minion or continuation by ID/title. Web chat supports Ego/Butler
selection, pre-start runtime choice and owned Minion search/resume.

Reply delivery retries unsent chunks after failure/restart. A crash between
provider send and local acknowledgement can duplicate the last chunk: external
APIs do not offer a common exactly-once delivery transaction. Interrupted model
requests are retained for inspection and are never silently rerun as new turns.

Declare inactive fleet nodes with `enabled: false`; they are not probed. Validate
on the local node first, finish regression checks/docs, commit and push, then
update remote checkouts/configuration and enable fleet membership. Validate each
node's view, central Tasks access and pairwise reachability after rollout.
All actual paths, node identities and live evidence stay in ignored local files.
