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

1. Establish `DIRECTIVES/PLANS/`, `DIRECTIVES/SPECS/`, and one installable
   Python component under `backend/`. Add a FastAPI entry point, explicit
   local configuration, and SQLite startup verification.
2. Define the provider-neutral turn and attachment boundaries. Implement
   Codex first and validate start, stream, cancel, resume, and process failure.
   Add OpenCode and Claude Code independently against the same contract.
3. Define agent identity and instructions. Bind each conversation to its
   agent, provider session, and working directory. Add memory persistence and
   retrieval once the scope and extraction policy are agreed.
4. Implement Telegram and Discord text and attachment adapters. Bind
   bot and conversation routes to agent IDs in configuration. Verify that a
   reply leaves through the original route and an attachment cannot escape
   its allocated workspace.
5. Prove Discord voice separately. Confirm join, receive, send, and disconnect
   against a test room before choosing how audio becomes an agent turn.
6. Reserve the tool and MCP module for a later increment.

## Decisions to discuss

- **Conversation ownership.** Start with one session per agent and platform
  conversation. A Discord thread would have independent context. Decide whether
  a named agent should intentionally share context across Telegram and Discord.
- **Learning.** Decide whether agents save durable memories on explicit request
  first or whether every completed turn can propose a memory for approval.
- **Voice interaction.** Decide between push-to-talk or explicit activation
  and a continuous two-way call. The choice affects interruption, latency, and
  what audio Wingman handles.
- **Provider control.** Use the documented Codex app-server and OpenCode ACP
  stdio interfaces. Claude Code's documented bidirectional CLI interface is
  print mode with streaming JSON. Confirm its session and interrupt behavior
  on an installed version before implementing support. Keep protocol details
  at the connector boundary.

## Verification

Run backend tests with temporary SQLite files and simulated provider and chat
events. Test credentials and a dedicated room are required for the live chat
and voice checks. Exercise each installed CLI with a disposable working
directory before recording live provider support. Start with one process
and SQLite. Reconsider Redis when a measured workflow needs cross-process
event delivery.
