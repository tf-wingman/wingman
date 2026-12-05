# Formation

## Formation projects and scheduling

Formation organizes work by project. All assigned project work goes through tasks.
Every project has a name, a workspace directory, and exactly one
[Project Manager](AGENT.md#agent-groups). Optional resources include a database,
a cache, and build or artifact directories.

Wingman or the Coordinator receiving the Commander's inquiry identifies
the relevant project. The agent harness implements project selection.

User-facing agents send scheduled reminders according to the
[DM routing rules](CONVERSATIONS.md#communication).

## Document libraries

Each project has a **Project Library** for its reference documents. The
Commander and agents choose what to document and in how much detail. A
library can hold just the project goals, detailed architecture and test
cases, or pointers to material in the project repository or workspace.

Formation has one **Shared Library** for documents useful across projects,
such as database design patterns or audit procedures.

Each library has an `INDEX.md` listing its documents. An agent working on a
project can consult both indexes and choose which documents to include in its turn.

## Formation task history

All agents coordinate work through Formation tasks. They call the Formation
API to create tasks and submit requests, questions,
answers, progress, and outputs. Formation appends each update to the relevant
task under the agent's identity.
Formation acts as scheduler and message queue. It listens
for changes across all tasks and uses each task's lifecycle and role
assignments to decide which agent should receive work. Task delivery is
push-only. Coding agents do not poll Formation or initiate their own turns.
Agents following a task can receive updates without taking the worker turn.

**Task** is the Wingman term for a unit of assigned project work. At
creation, its `payload` contains exactly three fields.

- `title` names the work.
- `description` gives the request, relevant background, and definition of done.
- `attachments` is an ordered list of [stored file references](FILES.md#file-storage) and can be empty.

The assignee's harness uses these three fields to build the initial prompt.
Project, participant, and timestamp
metadata stay outside the payload for routing, attribution, and tracking.

At creation each task has one creator and one assignee. The tester and
fixer are either both assigned or both absent. Every role references a
specific agent instance and is immutable. One instance can hold several roles.

Formation gives the task a stable ID and appends creation and every
subsequent change to its history. Tasks and history entries cannot be
deleted or edited in place. Append corrections, [scope amendments](#task-scope), status changes,
comments, file references, and test results. A correction identifies the
entry it supersedes and preserves the original.

Formation records the author and order of each entry. The appendage payload
for a comment or handoff contains exactly two fields.

- `comment` holds the author's text.
- `attachments` is an ordered list of [stored file references](FILES.md#file-storage) and can be empty.

At most one role works on a task at a time. The assignee does the initial
work, the tester checks submissions, and the fixer addresses findings.
Formation pushes the initial task payload to the Assignee. During a turn
it pushes new appendage payloads from other participants to the active
worker's harness in task history order. The worker incorporates them into
the ongoing turn. At handoff, Formation pushes the submission to the Tester,
the findings to the Fixer, or the correction back to the Tester, together
with relevant intervening updates. Each entry remains in the task history.

The current task view reflects the accumulated changes. An earlier
revision shows what the task said at that point in its history.

The [Formation task lifecycle](FORMATION_TASK_LIFECYCLE.md) defines role
presets, handoffs, and outcomes. Every review and fix advances the history.
When paused work becomes eligible to continue, Formation dispatches the
same agent in the same role with the relevant task history, including updates
received during the pause. For example,
an answer to the Fixer's outstanding question can make its turn eligible.
A task-wide user stop holds dispatch until the user or an agent with
authority over the work resumes it, or the task is cancelled.
A terminal status is final. To continue that work, create a new task and
include the earlier task ID in its related-task metadata array.
After a provider safety stop, the original task is permanently Blocked.
Any new attempt starts from scratch with brand-new agent instances.

### Task scope

A task's scope and definition of done can change only while the Assignee is
doing the initial work (**In Progress**). At **Submitted**, the scope is fixed
for all testing, fixing, and retesting. Comments, findings, and fixes continue
within that scope. Put any later scope change in a new task or drop it.

### Stopping and pausing task work

A worker yields its turn when it finishes. The user and any agent with
authority over the work can each stop or resume it. Either can resume
work stopped by the other. Record who ordered each action and when
execution actually stopped. Recoverable pauses
preserve the active phase. Formation enforces task-wide stops across all
roles, including pending handoffs, under the
[interruption and outcome rules](FORMATION_TASK_LIFECYCLE.md#interruptions-and-outcomes).

### Replacing an assignee

Replacing the Assignee on unfinished work requires a linked successor task.
On an authorized replacement, Formation hard-stops the entire original task,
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
