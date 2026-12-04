# Formation task fields and lifecycle

The [Formation spec](../SPECS/WINGMAN.md#formation-task-history) defines
the brief, fixed participant identities, append-only history, and linked
follow-up tasks. The field names, statuses, and acceptance policy below
are proposals for discussion.

## Ten fields at creation

| Purpose | Fields | Use |
| --- | --- | --- |
| Initial assignee brief (3) | `title`, `description`, `attachments` | Put the ask and definition of done in the description. Attachments are an ordered list of Files version references and can be empty. |
| Identification and routing (3) | `task_id`, `project_id`, `created_at` | Formation supplies the task ID and creation time. The project locates the task on its board. |
| Attribution and delivery (3) | `creator_agent_id`, `assignee_agent_id`, `tester_agent_id` | Bind the roles to agent instances at creation. Use null when the task has no tester. |
| Related work (1) | `related_task_ids` | An array of task IDs, initially empty for a standalone task. A successor points back to its predecessor. A link by itself implies no scheduling dependency. |

The board also shows an eleventh field, `status`, derived from the history.
The creator does not supply it. Comments, answers, amendments, submissions,
test evidence, and decisions are entries with an author and an order. The
harness can use the task ID to post a result while keeping routing metadata
out of the assignee's initial brief.

## Six candidate statuses

| Status | When it applies | Allowed next status |
| --- | --- | --- |
| Created | Formation has recorded the task and its participants. | In progress, Failed, Cancelled |
| In progress | The assignee has begun work. | Submitted, Failed, Cancelled |
| Submitted | The assignee has delivered a specific output against a specific brief revision. | Completed, Failed, Cancelled |
| Completed | The output has been accepted against that brief. | Terminal |
| Failed | The work cannot be finished under this assignment, or the submitted result failed acceptance. Record the reason. | Terminal |
| Cancelled | The work was withdrawn before a final decision. Record the reason. | Terminal |

A question, temporary outage, or wait for a specialist can recur. Append the
wait and its resolution to history and show it on the board alongside the
current status. A runtime retry can resume an active task under the same
agent identity. A permanently retired assignee calls for a terminal outcome
and a new linked task if another agent will do the work.

For example, a tester finds that a submitted invoice calculation mishandles
refunds. The tester appends the failing example. A final rejection takes the
task to Failed. A new task links to it and includes that example in its brief.
The original task still identifies exactly what the first assignee delivered.

## Who closes a task without a tester?

One option is for the tester to decide when assigned and for the creator to
accept the evidence otherwise. This gives Completed the same meaning on every
task. Where independent acceptance is required and the creator is also the
assignee, a distinct tester would need to be named at creation. Another
option is to close untested work on explicit submission and distinguish
delivery from verified acceptance wherever downstream work depends on it.
