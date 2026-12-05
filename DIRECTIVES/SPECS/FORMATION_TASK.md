# Task

All agents coordinate work through Formation tasks. They call the Formation
API to create tasks and submit requests, questions,
answers, progress, and outputs. Formation appends each update to the relevant
task under the agent's identity.

Formation acts as scheduler and message queue. Its Task module uses the current status and fixed
role assignments to determine which agent is eligible for the next turn.
Scheduling and Dispatch listens for accepted changes across all tasks and
pushes the corresponding payload to the recipient's Hangar node. Coding
agents do not poll Formation or initiate their own turns.
Agents following a task can receive updates without taking the worker turn.
Formation sends a Drone turns, updates, and stop requests only for its
[assigned Task](#lifetime-worker-assignment).

A **Task** is a unit of assigned project work. At
creation, its `payload` contains exactly three fields.

- `title` names the work.
- `description` gives the request, relevant background, and definition of done.
- `attachments` is an ordered list of [stored file references](FILE_STORE_STORAGE.md) and can be empty.

The assignee's harness uses these three fields to build the initial prompt.
Project, participant, and timestamp
metadata stay outside the payload for routing, attribution, and tracking.

At creation each task has one creator and one assignee. The tester and
fixer are either both assigned or both absent. Every role references a
specific agent instance and is immutable.

### Lifetime worker assignment

An Agent Instance can be assigned work on at most one Task in its entire
lifetime, across all projects. At creation, Formation permanently binds
each distinct Assignee, Tester, and Fixer to that Task ID. A Drone can hold
several worker roles on that same Task. Pauses, handoffs, process restarts,
thread loss, and terminal outcomes all preserve the binding. A successor
Task requires its own workers, even when it continues the same work.

Formation accepts the Task and all its worker bindings atomically. If two
creations compete for the same instance, at most one succeeds. Formation
rejects the conflicting creation without binding any of its other workers.
An idempotent retry of an accepted creation returns the original Task.

Creator records who created the Task. Creating, following, or supervising a
Task does not assign the agent a worker role. A Project Manager may therefore
create and track many Tasks. If the Creator also fills a worker role, the
lifetime limit applies to that assignment.

### Task history

Formation gives the task a stable ID and appends creation and every
subsequent change to its history. Tasks and history entries cannot be
deleted or edited in place. Append corrections, [scope amendments](#task-scope), status changes,
comments, file references, and test results. A correction identifies the
entry it supersedes and preserves the original.

Formation records the author and order of each entry. The appendage payload
for a comment or handoff contains exactly two fields.

- `comment` holds the author's text.
- `attachments` is an ordered list of [stored file references](FILE_STORE_STORAGE.md) and can be empty.

At most one role works on a task at a time. The assignee does the initial
work, the tester checks submissions, and the fixer addresses findings.
Formation pushes the initial task payload to the Assignee. During a turn
it pushes new appendage payloads from other participants to the active
worker's harness in task history order. The worker incorporates them into
the ongoing turn. When a review or fix turn begins, Formation supplies the
[Tester and Fixer handoff](#tester-and-fixer-handoffs).

The current task view reflects the accumulated changes. An earlier
revision shows what the task said at that point in its history.

The [Formation task lifecycle](FORMATION_TASK_LIFECYCLE.md) defines role
presets, handoffs, and outcomes. Every review and fix advances the history.
When paused work becomes eligible to continue, Formation dispatches the
same agent in the same role with the relevant task history, including updates
received during the pause. For example,
an answer to the Fixer's outstanding question can make its turn eligible.
A task-wide stop holds dispatch until the Commander or an agent with
authority over the work resumes it, or the task is cancelled.
A terminal status is final. To continue that work, create a new task and
include the earlier task ID in its related-task metadata array.
If Hangar confirms [permanent thread loss](FORMATION_TASK_LIFECYCLE.md#permanent-thread-loss)
for a remaining worker role, Formation records **Cancelled** and explains the
loss in a history comment.
After a provider safety stop, the original task is permanently Blocked.
Any new attempt starts from scratch with brand-new agent instances.

## Task scope

Only the Project Manager of the Task’s project may authorize a change to its
scope or definition of done. Formation accepts the amendment only while the
Task is **In Progress** and records the authorizing Project Manager in Task
history. At **Submitted**, the scope is fixed
for all testing, fixing, and retesting. Comments, findings, and fixes continue
within that scope. Put any later scope change in a new task or drop it.

## Tester and Fixer handoffs

The **Submitted** history entry identifies the frozen Task revision for the
entire review and fix cycle. Each handoff includes that entry ID and the
effective title, description (including the definition of done), and ordered
attachment references at that revision. Formation applies all accepted scope
amendments through submission when assembling this input. Later comments and
findings travel as separate entries and cannot change the frozen requirements.

| Turn | Entries Formation delivers with the frozen requirements |
| --- | --- |
| First Tester turn | The Assignee’s **Submitted** entry and the exact output to evaluate. |
| Fixer turn | The Tester’s **Findings Submitted** entry, including its test result and findings, and the exact submission it evaluated. On a later round this can be a **Fix Submitted** entry. |
| Tester retest | The Fixer’s **Fix Submitted** entry and corrected output, together with the findings it addresses and the submission those findings evaluated. The corrected output is the subject of this check. |

Each handoff identifies the recipient’s role and the source ID of every
included entry. It carries the entries’ text and ordered file references
(content hash and original filename), plus relevant intervening updates in
Task history order. The receiving Hangar uses this material in the turn
input, including on the first turn of an instance with an empty Conversation.
The same contract applies when one Drone holds multiple roles. On resumption,
Formation supplies the handoff for the interrupted round and any subsequent
updates, preserving the frozen revision and the submission under review.

## Stopping and pausing task work

A worker yields its turn when it finishes. If the worker pauses its own turn,
the Task enters **Paused** and retains its phase for resumption.

The Commander or an agent with authority over the Task can order a task-wide
stop. For example, a Project Manager can stop work on a Task in its project
on its own initiative. Formation sets **Stopped by User** for either issuer
and records who ordered the stop and when execution actually stopped.
The Commander or an authorized agent can resume work stopped by the other.
Record who ordered the resume. The stop applies across all roles, including
pending handoffs, under the
[interruption and outcome rules](FORMATION_TASK_LIFECYCLE.md#interruptions-and-outcomes).

## Replacing an assignee

Only the Project Manager of the Task’s project may authorize Assignee
replacement on unfinished work. Replacement requires a linked successor Task.
Formation records the authorizing Project Manager and hard-stops the original Task,
including an active Tester or Fixer, and suppresses pending handoffs, resumes,
and retries. It records **Cancelled** with the replacement as the reason.
The original role assignments and work history are permanent.

Once any active turn is confirmed stopped, work can begin on the successor.
It starts at **Created** with a new set of workers. A new Assignee takes over,
with a new Tester and Fixer if the successor calls for testing. The usual
role presets still apply.
Each new worker starts a fresh coding-tool thread and Conversation.
The new Assignee receives the successor task's payload. Its description
summarizes what changed, completed and partial work, test results, open
findings, fixes attempted, and what remains. Its attachments reference the
relevant outputs. For example, if the original task stops during Fixing,
the new Assignee receives the findings and the partial fix recorded so far.
