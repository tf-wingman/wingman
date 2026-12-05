# Coordinators, project managers, and task handoffs

A project is a large, self-contained unit of work with an end-to-end outcome.
The user can configure several coordinators across the cluster. Each project
has one user-facing coordinator and one project manager responsible for delivery.

For a billing launch, the user works with the project's Product Development
coordinator. The project manager recruits Legal to review the billing terms
and Engineering to implement the feature. Both contribute through tasks
in the same project. The coordinator reports the outcome to the user.

The user decides how to divide work across their factory. They can give two
teams separate projects with the same goal, for example to try two approaches
to billing. Each team works through its own project's coordinator, manager,
and tasks. If the teams duplicate effort or their changes clash, the user
is responsible for resolving it.

## Who owns which decision?

| Participant | Proposed responsibility |
| --- | --- |
| Coordinator | Understand the user's request, answer an inquiry, or use Formation to create a project, add a task, or update an existing task. Handle communication with the user for the project. |
| Project manager | Own delivery of the agreed project outcome. The project manager alone recruits every specialist and worker on the project. Break the work into tasks, set dependencies, and resolve exceptions within the project's authority. A named replacement can take over from the project and task records. |
| Specialist (domain expert) | Research questions, answer workers on their tasks, and prepare briefs or acceptance criteria for work that needs domain expertise. |
| Worker | Carry out an assigned task, ask questions on it, and return evidence for its definition of done. |
| Tester (when assigned) | Check the submitted version against the agreed criteria and record the result. |
| Fixer (when a tester is assigned) | Address the tester's findings and submit the corrected output for another check. |

## Where a real project can get stuck

**Amending the task payload during execution.** Suppose the user clarifies invoice
rounding over three messages. The coordinator appends each clarification to
the [task history](../SPECS/WINGMAN.md#formation-task-history) as a comment
payload. The active worker picks it up. The PM could append a single amendment
that cites those entries, states the new rule, and gives a worked example
for the worker and reviewer. Routine
comments and milestones leave the effective payload revision unchanged.

Queue the amendment by ID for the affected worker. Steer its active turn
when the connector supports it, or supply the amendment on the next turn.
Keep pending delivery recoverable across a restart and reuse the amendment
ID on retries. A worker's submission identifies the payload revision it
actually applied and the output version it produced.

At acceptance, check that the submission and review cover the same output
and the current payload revision. If the worker submitted just before the
rounding amendment arrived, preserve its submission against the earlier
revision and request the work or verification needed for the new one.

**A project feed is useful even when the manager is asleep.** Suppose a
frontend task depends on an accepted backend API contract. Record that
condition on the task. Once the version is accepted and other prerequisites
are met, Formation makes the frontend work eligible. The project manager
can follow the change in a summary. An incompatible contract revision or
a dependency that will miss the release date warrants a decision from the
manager. Replaying a notification must not create a second assignment.

**Specialists answer workers' questions on the task.** For example, an
engineer implementing billing asks which rounding rule applies. The project's
accounting specialist picks up the question, checks the billing policy, and
posts the rule and its source on the same task so the engineer can proceed.

**A specialist may need an answer from the user.** The specialist records
the question on its task. The project's coordinator asks the user and
records the answer on that task so work can resume. The team's shared
context includes the relevant answer and file versions. The private DM
history stays with the user and coordinator. Direct replies and follow-ups
use the routes in the [communication spec](../SPECS/WINGMAN.md#communication).

## Shared records when a node disconnects

Formation can own shared projects and tasks, Conversations the DM record,
and Files the document versions and bytes. These modules can run behind
one backend on a single PC. A task can reference the exact file version
instead of copying the document or the conversation into its history.

A central-only write path would conflict with the agreed ability to continue
local DMs through a network split. One option is to journal the exchange on
the node and tell the user which requested project changes are pending. On
reconnect, submit each pending operation with its original identity and
expected revision. A transport retry can then recover the original result.
Two separately sent user messages still count as two messages. Conflicting
edits return to the responsible agent for a decision.
