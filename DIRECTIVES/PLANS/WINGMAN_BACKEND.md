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

Telegram and Discord are planned. Leave the bot and channel configuration,
message and attachment behavior, conversation sharing, and Discord voice
interaction open. Possible questions include whether a route gets its own
history, how people activate an agent in a group, and whether voice runs in
discrete turns or as a conversation. Record decisions here before implementing
the adapters.

Discord documents a DAVE requirement for live voice. Verify two-way audio
with the selected library when the design reaches that point.
https://docs.discord.com/developers/topics/voice-connections

## Verification

Run the foundation tests with temporary SQLite files. Exercise each installed
CLI with a disposable working directory before recording live provider
support. Use simulated protocol frames for connector regression tests. Add
live chat and voice checks after the adapter scope is agreed. Start with one
process and SQLite. Reconsider Redis when a measured workflow needs
cross-process event delivery.
