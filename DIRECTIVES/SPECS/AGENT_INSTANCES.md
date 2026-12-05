# Agent instances and coding tools

## Agent templates

An Agent Template defines the instructions and default coding-tool settings
used to start an agent. Project Wingman supplies templates, and the Commander
can provide their own. For example, a template for a financial auditor could
instruct the agent to reconcile ledger entries against source documents.
Each template specifies a default model and reasoning effort.

The harness creates each instance from a template. The template applied at
initialization is fixed for that instance's lifetime. Edits to the reusable
template apply to newly created instances. The template format and the
filename for its instructions remain open.

## Agent invocation

Each Agent Instance has a stable ID, a display name, and exactly one
[Agent Group](AGENT_GROUPS.md). Two instances created from the same
template have distinct identities. Every fresh instance receives a new ID.

| Part of an instance | Lifetime |
| --- | --- |
| Coding tool and thread | At initialization the instance binds to its own thread in one coding tool. Only that instance uses the thread. Loss of the thread ends the instance. |
| Conversation | The instance has one ordered history in PostgreSQL, paired with its thread. A new instance starts its own Conversation. |
| Agent Template | The instance keeps the template and instructions it started with. |
| Model and reasoning effort | Start with the template defaults or override them at initialization. Either setting can change at any time within the bound coding tool's supported options. The thread and instance keep their identities. |

Agents run when they have work. A coding-tool process can exit between
turns. If its thread survives, the same instance can continue when it
receives input. If the thread is lost, the stored Conversation and agent ID
remain available as records of the former instance.

Formation pushes a task turn to the harness of the Drone assigned to the
active task role. The harness prepares the prompt using the instance's
instructions, the task payload or appendage, relevant Conversation entries,
and knowledge recalled from Hive Memory. It invokes the coding tool on the
instance's bound thread.

On [Assignee replacement](FORMATION.md#replacing-an-assignee), the new Drone
receives the successor task's payload, including relevant progress and output
references. It starts with a fresh coding-tool thread and a fresh Conversation.
The old instance's thread and Conversation stay with the old instance.

## Coding agent control

Codex, OpenCode, Claude Code, and Antigravity are examples of coding tools
on which a Wingman agent can be based, including for non-coding work.

The common connector contract covers starting or resuming a thread, running
a turn, streaming results, interrupting, and closing. The harness supplies
the prompt, relevant task history, and attachment references. Each connector exposes
its supported capabilities, streams provider turn events, and reports process
failures. Codex is the initial connector. The table lists the planned
interfaces. Live support for each provider requires verifying its
capabilities against the installed CLI.

An agent can receive a task turn from Formation without a chat account.
After a pause or restart, Formation dispatches the agent with the relevant
entries and file references from the task it is continuing. If the agent
cannot resume, Wingman reports the failure on that task. For example, a Fixer
can pause on task A, work on B, and receive an answer on A after a harness
restart. Formation sends the Fixer A's findings, file references, and answer.

Formation supplies inputs for the addressed task. Each task keeps its own
files and updates even if the same Drone also works on another task. An
agent can share selected instructions and files from a DM by adding them
to the task. A failed attempt to resume a DM preserves its recorded history.

| Connector | Programmatic interface |
| --- | --- |
| Codex | `codex app-server` using JSON-RPC over stdio. |
| OpenCode | `opencode acp` using the Agent Client Protocol over stdio. |
| Claude Code | Proposed `claude --print` with `stream-json` input and output. Verify resume, interrupt, and permission handling with an installed CLI before claiming support. |

https://learn.chatgpt.com/docs/app-server

https://opencode.ai/docs/cli/acp/

https://code.claude.com/docs/en/cli-reference
