# Formation task lifecycle

[Open the standalone HTML lifecycle diagram](FORMATION_TASK_LIFECYCLE.html).

## Roles at creation

Every Drone can serve as Assignee, Tester, or Fixer, regardless of template.
Only instances with no prior worker assignment are eligible for a new Task.
Each chosen instance can take successive roles and turns on that Task for
as long as the lifecycle requires. [Lifetime worker assignment](FORMATION_TASK.md#lifetime-worker-assignment)
Research, scoping, and implementation Tasks follow the same status transitions.
The roles assigned at creation determine whether a Task goes through Testing.

| Role | Required | Responsibility |
| --- | --- | --- |
| Creator | Always | Creates the task. |
| Assignee | Always | Performs the initial work. On a task without a Tester, decides the outcome. |
| Tester | When a Fixer is present | Tests each submitted result. Marks the task Done on a pass or submits findings for the Fixer. |
| Fixer (`fixer_agent_id`) | When a Tester is present | Addresses the Tester's findings and submits the correction for testing, or declares the task unachievable. |

Each role is a task field holding an Agent Instance ID when filled. Assignee,
Tester, and Fixer require the [Drone group](HANGAR_AGENT_REGISTRY.md#agent-groups). All choices are
immutable, including an empty role. Tester and Fixer must both be set or both
be null. The Commander may assign the same Drone to any combination of roles.
Only one role works on the task at a time. Each work entry records who acted
and in which role, even
when the same agent submits a fix and then tests it.

### Suggested role presets

| Preset | Assignee | Tester | Fixer |
| --- | --- | --- | --- |
| Direct | A | — | — |
| Assignee Fixes | A | B | A |
| Dedicated Fixer | A | B | C |
| Self-Test and Fix | A | A | A |
| Tester Fixes | A | B | B |

Letters denote agent identities and a dash means null. These presets are
shortcuts. For example, **Self-Test with Separate Fixer** (A, A, B) is
also valid. On a Direct task the description can ask the Assignee to check
its own work. Choosing Self-Test and Fix makes testing, findings, and any
retests visible as distinct steps in the task history.

## Work and handoffs

Every task starts at **Created** and has one current status. Its ordinary
lifecycle is strictly serial. The current worker's outcome ends its turn
and sets the next status. Formation records that outcome before the next
worker starts. Only a pause, stop, cancellation, or provider safety block
can interrupt this sequence, as described under [Interruptions and outcomes](#interruptions-and-outcomes).
Formation initiates each eligible turn by pushing the task input to the
agent assigned to the role, following the [task delivery rules](FORMATION_TASK.md).
For a new worker turn, Formation enters **In Progress**, **Testing**, or
**Fixing** only on Hangar’s connector-confirmed **started** report for the
currently eligible dispatch. Formation applies that report once. An accepted
input, an uncertain delivery, or a late report for a superseded dispatch
leaves the Task status unchanged. [Dispatch retries](CODEBASE.md#dispatch-retries)

```mermaid
flowchart TD
    created[Created] -->|Assignee starts| work[In Progress]
    work -->|No Tester, work complete| done([Done])
    work -->|Assignee submits to Tester| submitted[Submitted]
    submitted -->|Tester starts| testing[Testing]

    testing -->|Tester finds issues| findings[Findings Submitted]
    findings -->|Fixer starts| fixing[Fixing]
    fixing -->|Fixer submits correction| fixSubmitted[Fix Submitted]
    fixSubmitted -->|Tester retests| testing

    testing -->|Tester accepts submission| done
    work -->|Assignee declares task unachievable| failed([Failed])
    fixing -->|Fixer declares task unachievable| failed
```

| Status | What happened | Next in ordinary progress |
| --- | --- | --- |
| Created | Formation recorded the payload and fixed the roles. | In Progress when the Assignee starts. |
| In Progress | The Assignee is doing the initial work. | Done on success without a Tester, Submitted on delivery with a Tester, or Failed if the Assignee declares the task unachievable. |
| Submitted | The Assignee delivered an output for the Tester and yielded the turn. The [task scope](FORMATION_TASK.md#task-scope) is now fixed. | Testing when the Tester starts. |
| Testing | The Tester is checking the submission handed to it for this turn against the task's requirements. | Done if the Tester accepts the submission, or Findings Submitted if the Tester records issues. |
| Findings Submitted | The Tester recorded one or more findings against that submission and yielded the turn. | Fixing when the Fixer starts. |
| Fixing | The Fixer is addressing those findings. | Fix Submitted when the Fixer delivers the correction, or Failed if the Fixer declares the task unachievable. |
| Fix Submitted | The Fixer yielded the corrected output to the Tester. | Testing when the Tester starts the next check. |

The first submission can pass immediately. Each correction goes through
Testing again, including when the Tester is also the Fixer. A finding keeps
the task open for correction. **Failed** requires an explicit decision that
the task itself cannot be achieved. The Fixer can record this decision directly
from **Fixing** with a reason.

At every handoff, Formation supplies the frozen requirements and the
submission and findings required for that role and round, as specified in
[Tester and Fixer handoffs](FORMATION_TASK.md#tester-and-fixer-handoffs).
Each submission identifies the output being handed over. File attachments
reference the [stored file](FILE_STORE_STORAGE.md) by its content hash
and retain the original filename. The Tester's
**Done** or **Findings Submitted** entry identifies the submission it
evaluates and records the test result. The Fixer’s **Fix Submitted** entry
identifies the **Findings Submitted** entry it addresses. Every transition appends a new
entry. A second visit to Testing records a new check and preserves
earlier results.

## Interruptions and outcomes

```mermaid
flowchart LR
    phase["In Progress, Testing, or Fixing"] -->|Working agent decides it must pause| paused[Paused]
    paused -->|Same agent resumes same role and phase| phase

    prior["Status before task-wide stop"] -->|Commander or authorized agent stops task| stopped[Stopped by User]
    stopped -->|Commander or authorized agent resumes before cutoff| prior
    stopped -->|Current stop reaches 12 hours| cancelled([Cancelled])

    openTask["Any nonterminal status"] -->|User explicitly cancels| cancelled
    openTask -->|Project Manager authorizes Assignee replacement| cancelled
    openTask -->|Hangar confirms permanent thread loss for a remaining worker role| cancelled
    phase -->|Provider safety setting stops the turn| blocked([Blocked])
```

| Group | Status | Effect |
| --- | --- | --- |
| Agent decision | Paused | The working coding agent decides it must stop for now. It records why, for example to ask a follow-up question, get clarification, or wait for something it needs. Formation dispatches the same agent in the same role and phase when work can continue. |
| Workflow outcome | Done | Terminal. The Assignee finished a Direct task, or the Tester passed the output and the tested task is complete. |
| Workflow outcome | Failed | Terminal. The Assignee or Fixer explicitly judged the task unachievable and recorded the reason. |
| Provider safety stop | Blocked | Terminal. A provider safety setting stops the agent's turn. Formation marks the whole task Blocked, stops all work on it, and suppresses pending turns and retries. |
| Task-wide stop | Stopped by User | The Commander or an authorized agent ordered work to stop immediately. Hold all turns and retries. The Commander or an authorized agent can resume the task before the cutoff. The Commander can cancel it explicitly. |
| Task cancellation | Cancelled | Terminal for all roles. Applies on explicit user cancellation, expiry of the current task-wide stop, Assignee replacement authorized by the Task’s Project Manager, or confirmed permanent thread loss for a remaining worker role. Formation hard-stops any active turn and suppresses pending handoffs, resumes, and retries. |

[Assignee replacement](FORMATION_TASK.md#replacing-an-assignee) cancels the original
task from any nonterminal status, including Testing or Fixing. Once any active
turn is confirmed stopped, a linked successor starts at **Created** with a new
Assignee and, optionally, a new Tester and Fixer together. It carries forward
the original task's work, testing, and fixing progress.

A coding agent can choose Paused during In Progress, Testing, or Fixing.
If it asks a question and can keep working, its current phase continues.
The user and authorized agents can also explicitly stop or resume work
under the [stop and resume rules](FORMATION_TASK.md#stopping-and-pausing-task-work).

Blocked permanently ends the original task for every role. Any later
attempt requires a newly created task and brand-new agent instances for
all filled roles. They begin the work from scratch. The related-task link
preserves the history of the earlier attempt.

When Formation accepts a task-wide stop, record the issuer and the prior status,
hard-stop any active turn, and hold pending handoffs. Record the request and confirmation
that execution stopped separately. When the user or an authorized agent
requests resumption before the cutoff, append the
transition back to the prior status. An interrupted turn continues with the
same agent in the same role once its previous execution has stopped. A
pending handoff continues with its intended recipient. If the task was
already Paused, restore Paused with its original reason.

The cutoff is 12 hours after Formation accepts the current task-wide stop.
It applies only while that particular stop is in effect.
A late cutoff from an earlier stop or a late result from an interrupted
turn cannot advance the task. Explicit cancellation or expiry of the
current stop closes the task as Cancelled. All four terminal statuses
are final. Continuing work after a terminal status requires a linked new task.

### Permanent thread loss

When Hangar confirms that an instance has permanently lost its bound thread,
Formation checks its worker roles if its bound Task is still open. If any of those
worker roles can still take a turn, Formation records **Cancelled** and adds a
Task history comment naming the instance, the affected role, and the Task status
when the loss was confirmed. Recorded submissions and findings remain available.

For example, if the Assignee loses its thread after **Submitted**, a separate
Tester and Fixer can finish the Task. If that Assignee is also the Fixer,
the Task is cancelled because testing can still send findings to that instance.
