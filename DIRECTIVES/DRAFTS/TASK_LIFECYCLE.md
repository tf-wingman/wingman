# Formation task fields and lifecycle

The [Formation spec](../SPECS/WINGMAN.md#formation-task-history) defines
the task payload, fixed participant identities, append-only history, and linked
follow-up tasks. [Stopping and pausing task work](../SPECS/WINGMAN.md#stopping-and-pausing-task-work)
defines the Paused status and hard-stop authority. The metadata field names, other
statuses, and acceptance policy below are proposals for discussion.

## Ten fields at creation

| Purpose | Fields | Use |
| --- | --- | --- |
| Initial task payload (3) | `payload.title`, `payload.description`, `payload.attachments` | The harness uses these fields to build the assignee's prompt. |
| Identification and routing (3) | `task_id`, `project_id`, `created_at` | Formation supplies the task ID and creation time. The project locates the task on its board. |
| Attribution and delivery (3) | `creator_agent_id`, `assignee_agent_id`, `tester_agent_id` | Bind the roles to agent instances at creation. Use null when the task has no tester. |
| Related work (1) | `related_task_ids` | An array of task IDs, initially empty for a standalone task. A successor points back to its predecessor. A link by itself implies no scheduling dependency. |

The board also shows an eleventh field, `status`, derived from the history.
The creator does not supply it. Comments, answers, amendments, submissions,
test evidence, and decisions are entries with an author and an order. The
harness can use the task ID to post a result while keeping routing metadata
outside the payload. Comments on the task carry `payload.comment` and
`payload.attachments` into the active worker's context.

## Lifecycle with Paused

| Status | When it applies | Allowed next status |
| --- | --- | --- |
| Created | Formation has recorded the task and its participants. | In progress, Failed, Cancelled |
| In progress | The assignee has begun work. | Submitted on delivery, Paused if work stops unfinished |
| Paused | Work has stopped before the agent finished. Its phase and reason are recorded. | Resume the recorded phase, or record a separate terminal decision if the task is closed |
| Submitted | The assignee has delivered a specific output against a specific task payload revision. | Completed, Failed, Cancelled, or Paused if active testing is interrupted |
| Completed | The output has been accepted against that revision. | Terminal |
| Failed | The work cannot be finished under this assignment, or the submitted result failed acceptance. Record the reason. | Terminal |
| Cancelled | The work was withdrawn before a final decision. Record the reason. | Terminal |

For example, if the assignee asks a specialist a question and can continue
other work, the task stays In progress. If it must wait for the answer,
the task becomes Paused. On resumption the same assignee continues from
that point. A tester who pauses after submission resumes testing the
submitted output. Failure and cancellation decisions can close a task
under the proposed lifecycle. Stopping an agent that is still working
requires the authorized hard-stop signal.

For example, a tester finds that a submitted invoice calculation mishandles
refunds. The tester appends the failing example. A final rejection takes the
task to Failed. A new task links to it and includes that example in its payload.
The original task still identifies exactly what the first assignee delivered.

## Who closes a task without a tester?

One option is for the tester to decide when assigned and for the creator to
accept the evidence otherwise. This gives Completed the same meaning on every
task. Where independent acceptance is required and the creator is also the
assignee, a distinct tester would need to be named at creation. Another
option is to close untested work on explicit submission and distinguish
delivery from verified acceptance wherever downstream work depends on it.
