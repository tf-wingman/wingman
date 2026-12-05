# Wingman

Wingman is a self-hosted agent factory that can run on one PC or pool
several nodes. The Wingman monorepo in `main/` owns the agent runtime,
Tasks (Formation), and Files. The backend uses Python, FastAPI, and SQLite.
Deployment determines which components run on each node.

## Agent invocation

An agent template is a reusable definition of a role, instructions, and
coding-agent configuration. The harness spawns transient agent instances
from templates. Each instance has its own stable agent ID and display name.
Two agents spawned from the same template have distinct identities.

The harness assembles each turn from the request, conversation context,
relevant hive knowledge, and file references, then invokes the coding CLI.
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
| Tasks (Formation) | Project data, tasks, scheduling, and coordination across agents. Coordinators create tasks. Assigned agents append questions, milestones, and results to them. |
| Files | Durable storage and retrieval of every user upload and of agent outputs saved for future work. Stores file contents on disk or in S3, maintains stable references, and indexes stored files for discovery independently of the original chat or task. |

For example, a coordinator can attach a file received on Telegram to a
Formation task. A worker on another node can retrieve that file by its
reference. Conversations retains the DM exchange, Formation records progress
on the task, and Files keeps the document available for future work.

## Formation task history

**Task** is the Wingman term for a unit of assigned project work. At
creation, its `payload` contains exactly three fields.

- `title` names the work.
- `description` gives the request, relevant context, and definition of done.
- `attachments` is an ordered list of file-version references and can be empty.

Formation sends the task payload to the assignee's harness, which uses
these three fields to build the prompt. Project, participant, and timestamp
metadata stay outside the payload for routing, attribution, and tracking.

At creation each task has one creator, one assignee, and optionally one
tester. These roles reference specific agent instances. All three choices
are fixed for the life of the task, including an omitted tester.

Formation gives the task a stable ID and appends creation and every
subsequent change to its history. Tasks and history entries cannot be
deleted or edited in place. Append corrections, amendments, status changes,
comments, file references, and test results. A correction identifies the
entry it supersedes and preserves the original.

Formation records the author and order of each entry. A comment is
appended to the task. Its `payload` contains exactly two fields.

- `comment` holds the author's text.
- `attachments` is an ordered list of file-version references and can be empty.

At most one agent works on a task at a time, either the assignee or the
tester. Other participants can append comments while that agent works.
Its harness incorporates new comments from others into its ongoing context
in task history order. A comment posted between turns remains on the task
for the next worker. Posting a comment does not transfer the turn.

The current task view reflects the accumulated changes. An earlier
revision shows what the task said at that point in its history.

The lifecycle moves forward only. A terminal status is final. To continue
work that would require reopening a task, create a new task and include
the earlier task ID in its related-task metadata array.

### Assignee and tester turns

The task workflow assumes each participating agent remains accessible
and can resume whenever its turn comes again.

On a task with a tester, the assignee submits its result and yields the
work to the tester. If testing finds an issue, one of two workflows applies.

- **Assignee fixes** (default). The tester records findings and yields to
  the original assignee. The assignee submits the correction and yields
  to the tester again. The tester accepts the result when it passes.
- **Tester fixes**. The tester keeps the turn, fixes the issue, checks the
  result, and closes the task. Checking its fix is part of the tester's
  instructions and requires no further handoff.

A task without a tester skips testing. Results and findings retain the
authoring agent's identity in task history.

### Stopping and pausing task work

An agent finishes its assigned work itself. To stop that agent before it
finishes, another agent with authority over the work must send it a hard-stop
signal. Record who issued the signal and when the targeted work actually
stopped. When the agent finishes its work, its result advances to the next
lifecycle step, including testing if applicable.

Whenever work stops before it is finished, Formation sets the task status
to **Paused** and appends the reason and the phase reached. This covers a
model timeout, a cybersecurity flag that halts execution, waiting for a
follow-up answer, a blocker, or a hard stop that took effect.

Paused is nonterminal and preserves the assignment and progress already
made. When work resumes, append a resumption entry and continue the same
phase with the same agent. Pauses can recur. A retry must respect any
hard stop still in force. Terminal tasks stay closed.

### Replacing an assignee

To hand unfinished work to a different assignee, create a successor task
linked to the original. The original task keeps its assignee and history.
Before the successor starts, an authorized agent must hard-stop any prior
assignee still executing that work and confirm execution has stopped.
Earlier assignees cannot resume that work after the handoff.

This rule applies only to agents executing the work as assignees. Assigning
or starting a tester or reviewer does not trigger a hard stop. An assignee
handoff leaves any tester or reviewer working on its review.

## Communication

These rules apply to Telegram, Discord, and every future chat platform.

- **Who users can reach.** Only agents whose role includes talking to users
  and coordinating other agents can receive direct messages (DMs) from users.
- **How Wingman recognizes the user.** Each user must configure their own
  Discord username and Telegram username together under their Wingman user
  entry in the backend TOML file on every node in the cluster. Every node
  must have the same mapping. The two usernames can differ. During a
  network partition or a cluster split, a node may run its own Discord,
  Telegram, or other chat accounts. Its local configuration lets it
  recognize the user without contacting another node.
- **Whom the user is addressing.** Each exposed agent has its own account on
  each platform where it is available. Each account represents exactly one
  agent. The choice of bot or full account is an adapter implementation detail.
- **Where conversations happen.** The initial scope is one-to-one DMs.
  Group chats and shared channels are outside that scope.
- **What carries across platforms.** A user and an agent have one DM
  conversation across all their platforms. Every turn uses the same ordered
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
its supported capabilities. The harness binds a provider session to a
Wingman conversation and its working directory. Session identity stays intact
when a resume attempt fails.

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
