# Agent instances and coding tools

## Agent templates

The harness creates agents from built-in or Commander-provided templates.
A template defines instructions, a default model, and a default reasoning
effort. It can include skill setup instructions. Its file format remains open.

Agents can use capabilities provided by their coding tool, selected by the
agent or through Wingman defaults. A Wingman-managed inventory of tools,
plugins, skills, or MCP integrations is outside current scope.

## Agent invocation

Each instance has a display name and its own stable ID for attribution.

| Part of an instance | Rule |
| --- | --- |
| Coding-tool thread | Each instance starts its own thread and keeps it for life. The process can restart on that thread. Losing the thread ends the instance. |
| Conversation | One new Conversation per instance, stored in PostgreSQL and bound to its thread. |
| Template | Fixed for the life of the instance. |
| Model and reasoning effort | Either template default can change at creation or at any time afterward, within the bound coding tool's supported settings. |

Formation pushes the task payload or appendage to the assigned Drone. The
harness prepares the turn using that input, the instance's instructions,
relevant Conversation entries, and Hive Memory. It sends the prompt and
attachment references to the instance's coding-tool thread.

## Coding agent control

Connectors start or resume threads, run turns, stream results, interrupt
work, close sessions, and report capabilities and failures. Codex is the
initial connector. Verify each planned interface against the installed CLI.

After a pause or restart, Formation supplies the assigned task's history,
updates, and file references. If the agent cannot continue, Wingman records
the failure on that task. Other tasks' work and unrelated DMs stay separate.
A user-facing agent can share selected instructions and files on the task.
A failed attempt to resume a DM preserves its Conversation.

| Connector | Programmatic interface |
| --- | --- |
| Codex | `codex app-server` using JSON-RPC over stdio. |
| OpenCode | `opencode acp` using the Agent Client Protocol over stdio. |
| Claude Code | Proposed `claude --print` with `stream-json` input and output. Verify resume, interrupt, and permission handling with an installed CLI before claiming support. |

https://learn.chatgpt.com/docs/app-server

https://opencode.ai/docs/cli/acp/

https://code.claude.com/docs/en/cli-reference
