# Wingman backend plan

## Goal

Build Wingman as a backend-only monorepo in `main/`. Wingman makes configured
agents available for work such as software development, contract review, and
financial review. Each agent combines a coding CLI with its own instructions,
working context, and memory policy.

An invocation carries a prompt, context, and attachment references. Wingman
executes the invocation and exposes provider turn events.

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
4. Use the agreed Telegram and Discord DM rules to build the text and file
   adapters. Keep each platform in its own subpackage and share the interface
   that passes messages and attachment references to the harness.

## Decisions to discuss

### Proposed module boundaries

The [current spec](../SPECS/WINGMAN.md#module-boundaries) groups conversation
history and learned memory under the harness. An alternative is six Python
modules in the same backend process on each node.

| Module | Responsibility |
| --- | --- |
| Communication adapters | Receive DMs and files, identify the platform account and sender, send replies to the selected DM, and report the delivery outcome. |
| Conversations | Own the ordered history for a user and agent, the originating DM for each message, the last-used DM, and the record of which replies were delivered. |
| Agent harness | Resolve the agent definition and instructions, assemble context for a turn, and invoke the configured connector in the chosen workspace. |
| Coding-agent connectors | Control CLI processes and provider sessions, translate protocol events, and report the outcome of each turn. |
| Memory | Store and retrieve learned information, record its source, and enforce who can recall it. |
| Files | Store received and generated files, issue stable references, and resolve those references for an authorized conversation or turn. |

For example, if a CLI finishes a review before Discord disconnects, the
conversation can retain the answer and its file reference. The adapter can
retry delivery without asking the harness to repeat the review. Memory
extraction can be disabled and the conversation will still have the answer.

### Agent and provider decisions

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

Keep a single ordered history for the user and agent. The receiving account
identifies the agent. Each node uses the
same user-configured mapping of Discord and Telegram usernames. The adapter
supplies the sender's platform, username, and originating DM. Once Wingman
resolves the sender to the configured user, a message from either app
continues the same conversation. Keep the originating DM with each user
message for direct replies. Track the user's most recent inbound DM within
that conversation to route agent-initiated messages.

### Nonblocking follow-ups

The current DM spec is sufficient to begin adapter work. Revisit these cases
as the relevant behavior is implemented.

- **Unknown or changed usernames.** Decide how to handle an unrecognized
  sender or a renamed or reassigned username so that private history stays
  with its original user.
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
live DM checks as each adapter is implemented. Voice checks can follow if
voice enters scope. Start with one process and SQLite. Reconsider Redis
when a measured workflow needs cross-process event delivery.
