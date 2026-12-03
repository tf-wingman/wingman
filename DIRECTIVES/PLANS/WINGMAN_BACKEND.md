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
and agent. The receiving account identifies the agent. Each node uses the
same user-configured mapping of Discord and Telegram usernames. The adapter
supplies the sender's platform, username, and originating DM. Once Wingman
resolves the sender to the configured user, a message from either app
continues the same conversation. Keep the originating DM with each user
message for direct replies. Track the user's most recent inbound DM within
that conversation to route agent-initiated messages.

- **Remote coordination authority.** If the master coordinator is granted
  access to a worker on another node, can it interrupt a turn the local
  coordinator started? One option is for the master to request work and
  receive feedback while the local node arbitrates conflicting requests.
- **Returning remote feedback.** If a worker finishes while its node is
  disconnected from the requesting coordinator, one option is to retain
  the feedback for that coordinator to relay after reconnection. This
  preserves the user's conversation and its delivery rules.
- **Username changes.** Decide how to handle a renamed or reassigned
  username so that private history stays with its original user.
- **When a direct reply ends.** A user asks for a review on Telegram, gets
  “I’m working on it,” then messages the coordinator on Discord. Is the
  finished review the answer to the Telegram request or a new follow-up?
  One option is to keep the requested answer on Telegram even after an
  acknowledgment, and route later reminders and additional feedback to the
  most recently used DM.
- **Unavailable destination.** What happens to a reminder before the first
  DM, or to a reply when the chosen DM is unreachable? One option is to keep
  it pending. Decide when to retry and whether the destination can change.
- **History and files over time.** If a CLI session restarts or runs out of
  context, what must Wingman restore from the shared history? If a user
  later edits a message, deletes a file, or its platform download link
  expires, decide what the agent can still quote or reopen.

Account type, attachment handling, and voice interaction remain open. Revisit
Discord voice rooms separately if the scope expands beyond one-to-one DMs.

## Verification

Test two disconnected nodes with distinct agent chat accounts and the same
user entry. Give the user different Discord and Telegram usernames. Each
node should resolve both usernames to the same Wingman user using its local
configuration. Message one coordinator on Telegram and the other on Discord.
Verify each keeps its own history and last-used DM through reconnection.

Send identical text from the same user on Telegram and then Discord. Verify
that the node processes both messages in arrival order and records Discord
as the most recently used DM for that conversation.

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
