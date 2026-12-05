# Formation service

Formation manages Projects, document libraries, and append-only Tasks. It
schedules work and pushes Task inputs and updates to the Wingman node hosting
the recipient. Formation records the agent's results and dispatches handoffs.

## Specifications

- [Projects and libraries](FORMATION_PROJECTS.md) — Project ownership, the Project Library, the Shared Library, and scheduled reminders.
- [Tasks](FORMATION_TASKS.md) — Task history, payloads, dispatch, scope, and Assignee replacement.
- [Task lifecycle](FORMATION_TASK_LIFECYCLE.md) — Roles, serial handoffs, interruptions, and outcomes. [Lifecycle diagram](FORMATION_TASK_LIFECYCLE.html)
- [Formation API payloads](FORMATION_API.md)
