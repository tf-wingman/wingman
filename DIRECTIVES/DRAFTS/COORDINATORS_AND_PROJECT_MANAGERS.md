# Coordinators, project managers, and ticket handoffs

A project is a large, self-contained unit of work with an end-to-end outcome.
The user can configure several coordinators across the cluster. Each project
has one user-facing coordinator and one project manager responsible for delivery.

For a billing launch, the user works with the project's Product Development
coordinator. The project manager recruits Legal to review the billing terms
and Engineering to implement the feature. Both contribute through tickets
in the same project. The coordinator reports the outcome to the user.

The user decides how to divide work across their factory. They can give two
teams separate projects with the same goal, for example to try two approaches
to billing. Each team works through its own project's coordinator, manager,
and tickets. If the teams duplicate effort or their changes clash, the user
is responsible for resolving it.

## Who owns which decision?

| Participant | Proposed responsibility |
| --- | --- |
| Coordinator | Understand the user's request, answer an inquiry, or use Formation to create a project, add a ticket, or update an existing ticket. Handle communication with the user for the project. |
| Project manager | Own delivery of the agreed project outcome. Break it into tickets, set dependencies, request workers or specialists, and resolve exceptions within the project's authority. A named replacement can take over from the project and ticket records. |
| Specialist or worker | Take a ticket, ask questions on it, and return evidence for its definition of done. A specialist's deliverable may itself be a brief or acceptance criteria for another ticket. |
| Reviewer | Decide whether a particular version of a deliverable satisfies the agreed criteria. A worker submitting a result and a reviewer accepting it are separate actions. |

## Where a real project can get stuck

**A user can change a ticket while work is underway.** If the user changes
the billing rule after Engineering starts, the coordinator records the
change. The project manager identifies which implementation and review
tickets need the new rule. Earlier reviews stay tied to the version checked.

**Recruitment needs a limit and an outcome.** A project manager can publish
a ticket requesting a capability, a deliverable, and an allocation. An
eligible agent claims it through Formation. If no specialist is available,
the request stays visible with an owner who can wait, change the plan, or
escalate. Creating additional agents or letting specialists recruit further
would require delegated capacity and spending authority.

**A project feed is useful even when the manager is asleep.** Suppose a
frontend ticket depends on an accepted backend API contract. Record that
condition on the ticket. Once the version is accepted and other prerequisites
are met, Formation makes the frontend work eligible. The project manager
can follow the change in a summary. An incompatible contract revision or
a dependency that will miss the release date warrants a decision from the
manager. Replaying a notification must not create a second assignment.

**Someone must owe the next answer.** A milestone can be informational.
A blocking question needs an addressee, an open or answered state, and
an escalation destination if it goes unanswered. Other listeners can
contribute evidence. The project manager can find outstanding questions
after a restart even if nobody received the original notification.

**A specialist may need an answer from the user.** The specialist records
the question on its ticket. The project's coordinator asks the user and
records the answer on that ticket so work can resume. The team's shared
context includes the relevant answer and file versions. The private DM
history stays with the user and coordinator. Direct replies and follow-ups
use the routes in the [communication spec](../SPECS/WINGMAN.md#communication).

## Shared records when a node disconnects

Formation can own shared projects and tickets, Conversations the DM record,
and Files the document versions and bytes. These modules can run behind
one backend on a single PC. A ticket can reference the exact file version
instead of copying the document or the conversation into its history.

A central-only write path would conflict with the agreed ability to continue
local DMs through a network split. One option is to journal the exchange on
the node and tell the user which requested project changes are pending. On
reconnect, submit each pending operation with its original identity and
expected revision. A transport retry can then recover the original result.
Two separately sent user messages still count as two messages. Conflicting
edits return to the responsible agent for a decision.
