# Coordinators, project managers, and task handoffs

The [agent group specification](../SPECS/AGENT_GROUPS.md) defines the
project custodian and the agents it works with.

## Project decisions under discussion

- Can Wingman and a node Coordinator each create a project when an inquiry
  arrives? How do they choose between opening a task and updating one?
- One proposal puts the Project Manager in charge of recruiting every
  Specialist and Drone, breaking the work into tasks, setting dependencies,
  and handling exceptions. A replacement manager could take over using the
  project and task records.

A project can represent a large, self-contained outcome. For example, a
billing launch can include both legal review and engineering in one project.
The Commander decides how to divide work and can also create projects with
overlapping goals. The Commander resolves any resulting duplication or clashes.

## Where a real project can get stuck

**Collecting a scope change while the Assignee works.** Suppose the user
clarifies invoice rounding over three messages. The coordinator appends each
clarification to the [task history](../SPECS/FORMATION.md#formation-task-history) as a comment
payload. The Assignee receives it. The PM could append a single amendment
that cites those entries, states the new rule, and gives a worked example
for the worker and reviewer. Routine
comments and milestones leave the effective payload revision unchanged.

The [task scope rule](../SPECS/FORMATION.md#task-scope) determines when that
amendment can be submitted. The proposed amendment ID could let Formation
recover delivery to the Assignee across a restart. The submission could
identify the payload revision applied and the output produced.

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
the question on its task. Wingman or the node Coordinator that received
the inquiry asks the Commander and records the answer on that task. The team's shared
context includes the relevant answer and file references. The private DM
history stays with the Commander and the agent they addressed. Direct replies and follow-ups
use the routes in the [communication spec](../SPECS/CONVERSATIONS.md#communication).

## Shared records when a node disconnects

Formation can own shared projects and tasks, Conversations the DM record,
and Files the immutable file contents. These modules can run behind
one backend on a single PC. A task can reference the stored file by hash
instead of copying the document or the conversation into its history.

The [deployment spec](../SPECS/WINGMAN.md#deployment) assumes a connected
cluster. If a future scope includes disconnected nodes, one option is to
journal the exchange on the node and tell the user which changes are pending. On
reconnect, submit each pending operation with its original identity and
expected revision. A transport retry can then recover the original result.
Two separately sent user messages still count as two messages. Conflicting
edits return to the responsible agent for a decision.
