# Wingman

Wingman is a self-hosted agent factory that can run on one PC or pool
several nodes. The Wingman monorepo in `main/` owns the agent runtime,
Tasks (Formation), and Files. The backend uses Python, FastAPI, and SQLite.
Deployment determines which components run on each node.

## User responsibilities

1. **Cluster ownership.** Each Wingman cluster has one human user, who
   deploys, manages, and uses it themselves.
2. **Account management.** The user is responsible for managing their own
   accounts on the chat platforms they connect to Wingman and keeping the
   corresponding handles current in every node's backend configuration.

## Agent invocation

An agent template is a reusable definition of a role, instructions, and
coding-agent configuration. The harness spawns transient agent instances
from templates. Each instance has its own stable agent ID and display name.
Two agents spawned from the same template have distinct identities.

Every Wingman agent, including a coordinator, performs assigned work on a
Formation task. Formation pushes the task input to the assigned agent's
harness. The harness combines it with the agent's instructions and
relevant hive knowledge, then invokes the coding CLI.
A provider process can stop while its agent ID remains on record for
attribution. A fresh instance receives a new ID even if it uses the same
template.

## Node coordinators

Each node runs its own coordinators. Each coordinator is a distinct agent
with its own chat accounts. Its conversation history and last-used DM are
specific to each user who talks to it. Local conversations can continue
when the node loses contact with the rest of the cluster.

A coordinator on the master node may also be granted permission to
coordinate project work across nodes. Those nodes keep
their own coordinators. A user's DM to one coordinator belongs to that
conversation regardless of where an agent carries out the requested work.

## Module boundaries

| Module | Owns |
| --- | --- |
| Communication adapters | Platform accounts and DM transport. Each adapter receives messages and uploads, delivers replies and files to the selected DM, and reports delivery outcomes. |
| Conversations | The authoritative exchange for each user–agent pair, including ordered messages, file references, reply destinations, and delivery status. Supplies conversation context to authorized callers. |
| Agent harness | Agent templates, spawned instance identities, workspaces, and context assembly for each turn. Invokes the configured coding-agent connector. |
| Coding-agent connectors | CLI sessions, turns, streaming, interruptions, and process outcomes. Each provider has its own adapter behind a common interface. |
| Hive Memory | Shared knowledge that agents contribute and recall across the cluster, with evidence and context for each learning. Includes a user dictionary for vocabulary, expressions, and tentative interpretations. |
| Tasks (Formation) | Project data, task history, scheduling, and the message queue through which agents coordinate work. Routes task updates and handoffs to their consumers. |
| Files | Simple storage and retrieval of immutable files on disk or in S3. A content hash identifies each stored file. |

For example, a coordinator can create or update a Formation task with the
user's request and a file received on Telegram. A worker on another node receives
the request through the task, retrieves the file by reference, and posts
its result to the task. The coordinator can then relay the result to the
user. Conversations retains the private DM exchange. The coordinator
chooses which instructions and file references to include on the task.

## File storage

Before uploading a user attachment or an agent output, compute its content
checksum and check whether Files already stores that hash. On a match, link
the existing file without uploading its bytes again. Otherwise, upload it
and link it once storage succeeds.

Each attachment carries the content hash and its original filename. Identical
bytes share one stored file even when attached under different names. Changed
bytes produce a different hash and a separate immutable file, even under the
same filename. Files maintains no document versions.

## Formation task history

Agents record requests, questions, answers, progress, and outputs on the
relevant task. Formation acts as scheduler and message queue. It listens
for changes across all tasks and uses each task's lifecycle and role
assignments to decide which agent should receive work. Task delivery is
push-only. Coding agents do not poll Formation or initiate their own turns.
Agents following a task can receive updates without taking the worker turn.

**Task** is the Wingman term for a unit of assigned project work. At
creation, its `payload` contains exactly three fields.

- `title` names the work.
- `description` gives the request, relevant context, and definition of done.
- `attachments` is an ordered list of [stored file references](#file-storage) and can be empty.

The assignee's harness uses these three fields to build the initial prompt.
Project, participant, and timestamp
metadata stay outside the payload for routing, attribution, and tracking.

At creation each task has one creator and one assignee. The tester and
fixer are either both assigned or both absent. Every role references a
specific agent instance and is immutable. One instance can hold several roles.

Formation gives the task a stable ID and appends creation and every
subsequent change to its history. Tasks and history entries cannot be
deleted or edited in place. Append corrections, amendments, status changes,
comments, file references, and test results. A correction identifies the
entry it supersedes and preserves the original.

Formation records the author and order of each entry. The appendage payload
for a comment or handoff contains exactly two fields.

- `comment` holds the author's text.
- `attachments` is an ordered list of [stored file references](#file-storage) and can be empty.

At most one role works on a task at a time. The assignee does the initial
work, the tester checks submissions, and the fixer addresses findings.
Formation pushes the initial task payload to the Assignee. During a turn
it pushes new appendage payloads from other participants to the active
worker's harness in task history order. The worker incorporates them into
the ongoing turn. At handoff, Formation pushes the submission to the Tester,
the findings to the Fixer, or the correction back to the Tester, together
with relevant intervening updates. Each entry remains in the task history.

The current task view reflects the accumulated changes. An earlier
revision shows what the task said at that point in its history.

The [Formation task lifecycle](FORMATION_TASK_LIFECYCLE.md) defines role
presets, handoffs, and outcomes. Every review and fix advances the history.
When paused work becomes eligible to continue, Formation dispatches the
same role and agent with the task context and relevant updates. For example,
an answer to the Fixer's outstanding question can make its turn eligible.
A task-wide user stop holds dispatch until the user or an agent with
authority over the work resumes it, or the task is cancelled.
A terminal status is final. To continue that work, create a new task and
include the earlier task ID in its related-task metadata array.
After a provider safety stop, the original task is permanently Blocked.
Any new attempt starts from scratch with brand-new agent instances.

### Stopping and pausing task work

A worker yields its turn when it finishes. The user and any agent with
authority over the work can each stop or resume it. Either can resume
work stopped by the other. Record who ordered each action and when
execution actually stopped. Recoverable pauses
preserve the active phase. Formation enforces task-wide stops across all
roles, including pending handoffs, under the
[interruption and outcome rules](FORMATION_TASK_LIFECYCLE.md#interruptions-and-outcomes).

### Replacing an assignee

To hand unfinished work to a different assignee, Formation creates a successor
task linked to the original. Include what changed, work already done, outputs
produced, and what remains. The original task keeps its assignee and history.
Before the successor starts, an authorized agent must hard-stop any prior
assignee still executing that work and confirm execution has stopped.
Earlier assignees cannot resume that work after the handoff.

This replacement rule applies to work executing in the assignee role.
Ordinary handoffs to a tester or fixer happen when the preceding role
yields. Replacing an assignee leaves an ongoing review with its tester.

## Communication

These rules apply to Telegram, Discord, and every future chat platform.

- **Who users can reach.** Only agents whose role includes talking to users
  and coordinating other agents can receive direct messages (DMs) from users.
- **How Wingman recognizes the user.** Each node's backend TOML file maps
  the user's Discord and Telegram handles to the same Wingman user entry.
  The handles can differ between platforms. Every node uses the same
  mapping to recognize the user on the sending platform. During a
  network partition or a cluster split, a node may run its own Discord,
  Telegram, or other chat accounts. Its local configuration lets it
  recognize the user without contacting another node.
- **Whom the user is addressing.** Each exposed agent has its own account on
  each platform where it is available. Each account represents exactly one
  agent. The choice of bot or full account is an adapter implementation detail.
- **Where conversations happen.** The initial scope is one-to-one DMs.
  Group chats and shared channels are outside that scope.
- **What carries across platforms.** A user and an agent have one DM
  conversation across all their platforms. Every DM turn uses the same ordered
  history and working context, including prior user messages, agent replies,
  and references to files they discussed. Switching platforms continues
  that conversation. Conversations with a different user or a different
  agent stay separate.
- **Message order.** The node handling a conversation processes incoming
  messages in the order it receives them across platforms. If the user sends
  the same text twice, both messages are processed in their arrival order.
- **Direct replies.** The agent replies in the DM where the user sent the
  message, even if the user switches platforms before the reply is ready.
- **Agent-initiated messages.** For a follow-up, a scheduled reminder, or
  feedback relayed from another agent, use the DM where the user most
  recently messaged this agent as of send time. Only an incoming user
  message changes that destination.

Think of a manager speaking to the same employee through different DM apps.
If the manager sends a draft on Telegram and the employee identifies two
issues, the manager can open Discord and ask “How would you fix the second
one?” The agent answers in Discord using the draft and its earlier reply.
The Telegram exchange stays visible in Telegram. Switching apps does not
repost earlier messages or files. A later reminder also goes to Discord
if that is still where the manager last messaged the agent.

The [communication discussion](../PLANS/WINGMAN_BACKEND.md#communication-discussion)
tracks the remaining decisions about DM handling.

## Coding agent control

The common connector contract covers starting or resuming a session, running
a turn, streaming results, interrupting, and closing. Each connector exposes
its supported capabilities.

An agent can receive a task turn from Formation without a chat account.
When Formation dispatches work after a pause or restart, the agent continues
on the intended task with that task's context, files, and updates. If it cannot resume
that work, Wingman reports the failure on the task.

Work from other tasks and private DMs stays separate. A coordinator can
share relevant instructions and files by adding them to the task. A failed
attempt to resume a DM preserves the original conversation and its history.

| Connector | Programmatic interface |
| --- | --- |
| Codex | `codex app-server` using JSON-RPC over stdio. |
| OpenCode | `opencode acp` using the Agent Client Protocol over stdio. |
| Claude Code | Proposed `claude --print` with `stream-json` input and output. Verify resume, interrupt, and permission handling with an installed CLI before claiming support. |

https://learn.chatgpt.com/docs/app-server

https://opencode.ai/docs/cli/acp/

https://code.claude.com/docs/en/cli-reference

## State and configuration

The service takes an explicit TOML file. Deployment configuration and raw
credentials live outside the repository. The first backend verifies its
configured SQLite database at startup and exposes `GET /health`.

Knowledge belongs to the hive. An agent can recall what another agent
learned, along with the source and context needed to judge where it applies.
A dictionary entry can distinguish the user's stated meaning from an agent's
tentative interpretation. The originating DM history stays scoped to the
user and coordinator. Cross-platform DM continuity works independently of
memory extraction.

The first backend foundation provides service configuration and health.
Agent turns, chat adapters, memory extraction, and voice remain planned.
