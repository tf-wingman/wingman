# Agent Registry

Agent Registry tracks the instances hosted on this Hangar node, including idle
instances. It associates each instance with its workspace and coding-tool thread.
Hangar uses the registry to identify its hosted instances to Formation.

## Agent groups

Each Agent Instance belongs to exactly one group.

| Group | Assignment | Responsibility |
| --- | --- | --- |
| Wingman | One per cluster, usually on Main | Has full cluster access. The Commander's usual contact. |
| Coordinator | One per node, including Main | Administers that node and handles node-specific requests from the Commander. |
| Project Manager | One per Formation project, on any node | Tracks the project's tasks, documents, notes, and status. Wingman and Coordinators work with this agent on project tasks and status. |
| Drone | As needed | Carries out project work through Formation Tasks. Only Drones can fill the Assignee, Tester, or Fixer fields. |
| Direct Coding | As needed | Works with the Commander in a coding thread through the Wingman clients. Hangar owns its turns and Conversation. |

Wingman and the Main node's Coordinator are separate agents. Any two agents
in the cluster can communicate. Groups, instructions, and workflows guide
access. Agent authentication and permission enforcement are outside current scope.

## Agent templates

Agent Registry creates instances from [built-in templates](HANGAR_AGENTS.md) or Commander-provided templates.
A template defines instructions, a default model, and a default reasoning
effort. It can include skill setup instructions.
[Built-in runtime defaults](HANGAR_AGENTS.md#runtime-defaults)

Agents can use capabilities provided by their coding tool, selected by the
agent or through Hangar defaults. A Hangar-managed inventory of tools,
plugins, skills, or MCP integrations is outside current scope.

## Hosted instances

Each instance has a display name and its own stable ID for attribution.

| Part of an instance | Rule |
| --- | --- |
| Coding-tool thread | Each instance starts its own thread and keeps it for life. The process can restart on that thread. Losing the thread ends the instance. |
| Conversation | One new Conversation per instance, stored in PostgreSQL and bound to its thread. |
| Template | Fixed for the life of the instance. |
| Model and reasoning effort | Either template default can change at creation or at any time afterward, within the bound coding tool's supported settings. |

Each Drone instance can work on at most one Task in its lifetime. Two Tasks
that need accounting expertise use separate instances of the Accountant
template, each with its own thread and Conversation. Formation owns the
[lifetime worker assignment](FORMATION_TASK.md#lifetime-worker-assignment).

Direct Coding instances use compatible development and testing templates.
Hangar excludes them from Formation runtime registration and worker assignment.
