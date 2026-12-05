# Formation service

Formation manages Projects, document libraries, and append-only Tasks. It
schedules work and pushes Task inputs and updates to the Hangar node hosting
the recipient. Formation records the agent's results and dispatches handoffs.

## Modules

- [Projects and libraries](FORMATION_PROJECTS.md) — Project ownership, the Project Library, and the Shared Library.
- [Tasks](FORMATION_TASKS.md) — Append-only history, payloads, scope, and Assignee replacement. The [Task lifecycle](FORMATION_TASK_LIFECYCLE.md) defines roles, serial handoffs, interruptions, and outcomes. [Lifecycle diagram](FORMATION_TASK_LIFECYCLE.html)
- [Scheduling and dispatch](CODEBASE.md#task-delivery) — Schedules reminders and pushes eligible Task turns, updates, and handoffs to the recipient's Hangar node.

[Formation API payloads](FORMATION_API.md)
