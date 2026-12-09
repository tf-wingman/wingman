# Agent Harness

Agent Harness prepares input from a Commander DM or Formation payload for
the addressed instance. It uses the instance's instructions, relevant
Conversation entries, and Shared Memory. It records the exact prompt and
attachment references in Conversation before invoking the Coding Agent
Connector on the instance's bound thread. Updates to an active turn follow
the same path.

For a Drone, Hangar accepts Task deliveries only for the Task ID in its
[lifetime worker assignment](FORMATION_TASK.md#lifetime-worker-assignment).
It rejects mismatched inputs, including follower updates, before recording
them in the Drone’s Conversation or passing them to its thread. A stop for
a different Task must never interrupt the Drone’s turn.

An agent working on a project can consult the [Project Library and Shared Library](FORMATION_LIBRARY.md)
indexes and select documents for its turn.

## Coding Agent Connector

Connectors start or resume threads, run turns, stream results, interrupt
work, close sessions, and report capabilities and failures. OpenCode is
the default coding tool. Codex and Claude Code are also connector targets.
[Built-in runtime defaults](HANGAR_AGENTS.md#runtime-defaults)

After a pause or restart, Formation supplies the assigned task's history,
updates, and file references. If the agent cannot continue, Hangar reports
the failure to Formation for that task. Other tasks' work and unrelated DMs stay separate.
A user-facing agent can share selected instructions and files on the task.
A failed attempt to resume a DM preserves its Conversation.

When Hangar confirms permanent loss of a bound thread, it reports the affected
Agent Instance ID to Formation. A timeout or process restart alone is
insufficient to confirm loss. Formation applies the
[thread loss rule](FORMATION_TASK_LIFECYCLE.md#permanent-thread-loss).

| Connector | Programmatic interface |
| --- | --- |
| Codex | `codex app-server` using JSON-RPC over stdio. |
| OpenCode | `opencode acp` using the Agent Client Protocol over stdio. |
| Claude Code | `claude-agent-acp` using the Agent Client Protocol over stdio. |

https://learn.chatgpt.com/docs/app-server

https://opencode.ai/docs/cli/acp/

## Designing for transient agents

An agent runs when it has work. The coding tool runs the agent loop with
the model. The harness supplies instructions and tools. The instance's
Conversation persists between turns.
