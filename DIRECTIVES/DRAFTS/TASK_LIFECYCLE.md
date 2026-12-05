# Formation task details

The [task history spec](../SPECS/WINGMAN.md#formation-task-history) defines
the payloads. The [lifecycle spec](../SPECS/FORMATION_TASK_LIFECYCLE.md)
defines the roles, statuses, and outcomes.

## Proposed metadata layout

| Purpose | Fields | Use |
| --- | --- | --- |
| Identification and routing | `task_id`, `project_id`, `created_at` | Formation supplies the task ID and creation time. The project locates the task on its board. |
| Attribution and delivery | `creator_agent_id`, `assignee_agent_id`, `tester_agent_id`, `fixer_agent_id` | Store the four role assignments alongside the payload. |
| Related work | `related_task_ids` | Start with an empty array for a standalone task. A successor references its predecessor. A link by itself implies no scheduling dependency. |

This layout gives eleven fields at creation, counting the three payload
fields individually. The board would show a twelfth, `status`, derived
from task history.

## Open questions

- How long should a task remain Stopped by User before automatic cancellation?
- A separate Fixer can discover that the requested correction is impossible.
  How should it hand that evidence back to the Tester for a Failed decision
  when it has no corrected output to submit?
