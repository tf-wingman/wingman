# Wingman backend plan

## Goal

Build Wingman as a backend-only monorepo in `main/`. Wingman makes configured
agents available for work such as software development, contract review, and
financial review. Each agent combines a coding CLI with its own instructions,
working context, memory policy, and future tool and MCP configuration.

An invocation carries a prompt, attachment references, context, and tool-use
instructions. Wingman executes the invocation and exposes provider turn
events. A separate task product owns task intake, assignment, scheduling,
status updates, and completion reporting. A successful turn is a provider
outcome. Task acceptance belongs to that separate product.

## First cut

1. **Foundation implemented.** The repo has a single installable Python
   component under `backend/`, a FastAPI entry point, explicit local TOML
   configuration, and SQLite startup verification.
2. Define the provider-neutral turn and attachment boundaries. Implement
   Codex first and validate start, stream, cancel, resume, and process failure.
   Add OpenCode and Claude Code independently against the same contract.
3. Define agent identity and instructions. Bind each conversation to its
   agent, provider session, and working directory. Add memory persistence and
   retrieval once the scope and extraction policy are agreed.
4. Reserve the tool and MCP module for a later increment.
5. Return to Telegram and Discord after the communication design discussion.
   Keep each platform in its own subpackage and settle what belongs in a
   shared input and output contract before implementing either adapter.

## Decisions to discuss

- **Agent descriptions.** One option is a stable agent ID and provider
  settings in TOML, with a path to a Markdown instruction file. Decide
  whether an instruction edit takes effect on the next turn or only in a new
  conversation.
- **Learning.** Decide whether agents save durable memories on explicit request
  first or whether every completed turn can propose a memory for approval.
- **Provider control.** Use the documented Codex app-server and OpenCode ACP
  stdio interfaces. Claude Code's documented bidirectional CLI interface is
  print mode with streaming JSON. Confirm its session and interrupt behavior
  on an installed version before implementing support. Keep protocol details
  at the connector boundary.

## Communication discussion

The [communication spec](../SPECS/WINGMAN.md#communication) establishes
DM-only access to user-facing coordinators, dedicated platform accounts, and
one conversation per user and agent across platforms.

One option is for the harness to keep a single ordered history for the user
and agent. The receiving account identifies the agent.
The adapter supplies the sender's platform ID and the originating DM. Once
Wingman resolves the sender to a known user, a message from either app
continues the same conversation. Keep the originating DM with each user
message for direct replies. Track the user's most recent inbound DM within
that conversation to route agent-initiated messages.

- **User identity.** One simple starting point is for the operator to map
  each user's platform IDs in configuration. A pairing flow is another
  option. Matching display names alone cannot establish that two accounts
  belong to the same person.
- **Overlapping messages.** If a Discord follow-up arrives while the agent is
  answering on Telegram, one option is to run the follow-up after the current
  turn so it can use the completed reply.

Account type, attachment handling, and voice interaction remain open. Revisit
Discord voice rooms separately if the scope expands beyond one-to-one DMs.

## Verification

For chat routing, simulate a user sending a file on Telegram and then asking
about it on Discord before the Telegram reply is ready. Deliver the pending
reply to Telegram. Immediately trigger a reminder and verify it goes to
Discord, the user's last inbound DM. The reply to the Discord question
should arrive in Discord and use the file without reposting it.

Run the foundation tests with temporary SQLite files. Exercise each installed
CLI with a disposable working directory before recording live provider
support. Use simulated protocol frames for connector regression tests. Add
live chat and voice checks after the adapter scope is agreed. Start with one
process and SQLite. Reconsider Redis when a measured workflow needs
cross-process event delivery.
