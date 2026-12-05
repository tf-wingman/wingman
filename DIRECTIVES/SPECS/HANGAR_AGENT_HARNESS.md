# Agent Harness

## Agent groups

Each Agent Instance belongs to exactly one group.

| Group | Assignment | Responsibility |
| --- | --- | --- |
| Wingman | One per cluster, usually on Main | Has full cluster access. The Commander's usual contact. |
| Coordinator | One per node, including Main | Administers that node and handles node-specific requests from the Commander. |
| Project Manager | One per Formation project, on any node | Tracks the project's tasks, documents, notes, and status. Wingman and Coordinators work with this agent on project tasks and status. |
| Specialist | As needed | Helps the Project Manager research topics, maintain documents and specifications, clarify scope, and prepare tasks. |
| Drone | As needed | Carries out task work. Only Drones can fill the Assignee, Tester, or Fixer fields. |

Wingman and the Main node's Coordinator are separate agents. Any two agents
in the cluster can communicate. Groups, instructions, and workflows guide
access. Agent authentication and permission enforcement are outside current scope.

## Agent templates

The harness creates agents from built-in or Commander-provided templates.
A template defines instructions, a default model, and a default reasoning
effort. It can include skill setup instructions.

Agents can use capabilities provided by their coding tool, selected by the
agent or through Hangar defaults. A Hangar-managed inventory of tools,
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
relevant Conversation entries, and Shared Memory. It sends the prompt and
attachment references to the instance's coding-tool thread.

An agent working on a project can consult the [Project Library and Shared Library](FORMATION_PROJECT.md#document-libraries)
indexes and select documents for its turn.

## Coding Agent Connector

Connectors start or resume threads, run turns, stream results, interrupt
work, close sessions, and report capabilities and failures. Codex is the
initial connector. OpenCode and Claude Code are also connector targets.

After a pause or restart, Formation supplies the assigned task's history,
updates, and file references. If the agent cannot continue, Hangar reports
the failure to Formation for that task. Other tasks' work and unrelated DMs stay separate.
A user-facing agent can share selected instructions and files on the task.
A failed attempt to resume a DM preserves its Conversation.

| Connector | Programmatic interface |
| --- | --- |
| Codex | `codex app-server` using JSON-RPC over stdio. |
| OpenCode | `opencode acp` using the Agent Client Protocol over stdio. |

https://learn.chatgpt.com/docs/app-server

https://opencode.ai/docs/cli/acp/

## Designing for transient agents

An agent runs when it has work. The coding tool runs the agent loop with
the model. The harness supplies instructions and tools. The instance's
Conversation persists between turns.

Describe expertise such as accounting in a template. Use the group to say
what the instance does in the factory. A Specialist with accounting expertise
can help a Project Manager scope an audit. A Drone with that expertise can
perform the audit. Both can draw on Shared Memory.
