# Formation service

Formation manages Projects, document libraries, and append-only Tasks. It
schedules work and pushes Task inputs and updates to the Hangar node hosting
the recipient. Formation records the agent's results and dispatches handoffs.

## Modules

- [Project](FORMATION_PROJECT.md) — Project identity, workspace, Project Manager assignment, and optional resources.
- [Library](FORMATION_LIBRARY.md) — Document membership and indexes for the Project Libraries and the Shared Library.
- [Task](FORMATION_TASK.md) — Append-only history, payloads, scope, and Assignee replacement. The [Task lifecycle](FORMATION_TASK_LIFECYCLE.md) defines roles, serial handoffs, interruptions, and outcomes. [Lifecycle diagram](FORMATION_TASK_LIFECYCLE.html)
- [Scheduling and Dispatch](FORMATION_TASK.md) — Schedules reminders and pushes eligible Task turns, updates, and handoffs to the recipient's Hangar node. User-facing agents deliver reminders according to the [DM routing rules](HANGAR_CHAT_ADAPTER.md).

[Formation API payloads](FORMATION_API.md)
