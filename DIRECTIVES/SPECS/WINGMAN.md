# Wingman

Wingman runs a collection of named agents for work such as software
development, contract review, and financial review. The first monorepo
component is the Python backend. FastAPI serves the local service. SQLite
stores Wingman-owned state. Add Redis only for a demonstrated cross-process
use case.

## Agent invocation

A Wingman agent has a stable ID, a display name, a coding-agent connector,
instructions, a memory policy, and references to its tool and MCP choices. A
work request provides a prompt, context, attachment references, and tool-use
instructions. The harness resolves the agent's configuration and invokes a
coding CLI through its connector.

Wingman owns conversation routing and CLI turn execution. A turn outcome
describes what happened in the CLI. Formation owns project work and its
acceptance.

## Project coordination through Formation

Formation is a planned, separate product that centrally manages project
information, data, and tickets for the cluster. A project can be a software
build, an audit, or any other body of work the cluster undertakes.

A coordinator requests project work by creating a Formation ticket with the
request, relevant files and context, and a definition of done. A cluster
agent takes the ticket and works on it. The agent posts questions, feedback,
milestones, and results on that same ticket. Interested agents and
coordinators can listen for updates and act on them. All project assignments
go through this ticket pipeline, including work carried out on another node.

Formation owns the real-time ticket pipeline, including assignment,
scheduling, and update delivery. Its messaging model remains open. For
urgent interruptions, a coordinator can request a hard stop of an agent
through a separate mechanism. Formation defines that mechanism and its
authority rules.

## Node coordinators

Each node runs its own coordinators. Each coordinator is a distinct agent
with its own chat accounts. Its conversation history and last-used DM are
specific to each user who talks to it. Local conversations can continue
when the node loses contact with the rest of the cluster.

A coordinator on the master node may also be granted permission to
coordinate project work across nodes through Formation. Those nodes keep
their own coordinators. A user's DM to one coordinator belongs to that
conversation regardless of where an agent carries out the requested work.

## Module boundaries

| Module | Owns |
| --- | --- |
| `communication/` | Platform accounts, direct message I/O, attachments, and routing to the addressed agent. Each chat platform has its own adapter. |
| `coding_agents/` | CLI sessions and turns, provider event translation, and process lifecycle. Codex, OpenCode, and Claude Code live in separate subpackages. |
| `tools/` | Reserved for the tool and MCP registry and its policies. |
| `harness/` | Agent identity and instructions, conversation ownership, and memory storage, retrieval, and extraction. |

The application composes the modules. Communication adapters resolve a route
and hand the message to the harness. The harness calls a connector using
provider-neutral input. The connector returns typed turn events. Platform API
objects and CLI protocol messages stay in their respective adapters.

## Communication

These rules apply to Telegram, Discord, and every future chat platform.

- **Who users can reach.** Only agents whose role includes talking to users
  and coordinating other agents can receive direct messages (DMs) from users.
  The coordinator can create Formation tickets on the user's behalf.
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
configured SQLite database at startup and exposes `GET /health`. Add schema
when the harness introduces its first durable record.

Conversation history and learned memories are distinct concepts. Learned
memory belongs to an agent under its configured policy and carries a source
reference. Cross-platform DM continuity is part of conversation history
and works independently of any memory extraction policy.

The first backend foundation provides service configuration and health.
Agent turns, chat adapters, memory extraction, and voice remain planned.
