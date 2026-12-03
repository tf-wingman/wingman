# Coordinators, project managers, and ticket handoffs

The user chooses the roles of their coordinators. Product Development,
Accounting, and Legal could each have a coordinator the user can reach.
Several coordinators may contribute to the same project. This draft explores
who can commit work, who carries it out, and who owes the user an answer.

## Who owns which decision?

| Participant | Proposed responsibility |
| --- | --- |
| Coordinator | Understand the request, answer an inquiry, or use Formation to create a project, add a ticket, or propose a change to existing work. Keep track of the answer owed to the user. |
| Project manager | Own delivery of the agreed project outcome. Break it into tickets, set dependencies, request workers or specialists, and resolve exceptions within the project's authority. A named replacement can take over from the project and ticket records. |
| Specialist or worker | Take a ticket, ask questions on it, and return evidence for its definition of done. A specialist's deliverable may itself be a brief or acceptance criteria for another ticket. |
| Reviewer | Decide whether a particular version of a deliverable satisfies the agreed criteria. A worker submitting a result and a reviewer accepting it are separate actions. |

These roles fit the existing agent harness and Formation. A small project
might let its coordinator also act as project manager. Start with one
accountable manager per project. On handover, record the new owner so a
returning former manager cannot issue conflicting staffing decisions.

## Where a real project can get stuck

**Several coordinators can hear different parts of one request.** Product
asks for a billing launch while Accounting is already working on it. Both
can find the same project if authorized. A common project ID and an explicit
link from each request to its ticket let both coordinators follow it. If
two projects plausibly fit, ask the user which one they mean. If two
projects were already opened for the same outcome, let their owners link
the duplicate to the continuing project and preserve both requests. A
status inquiry can be answered from the records without creating work.

**An edit can change a promise already being delivered.** Suppose Accounting
asks to change the rounding rule after Engineering starts. Record who
requested the change and which ticket revision it affects. Within delegated
authority the project manager can revise the brief and identify affected
work. A conflict between user instructions or a change outside the mandate
goes back to the user. Keep the earlier submission and its review tied to
the version they covered.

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

**Someone must also own the human reply.** The coordinator that received a
request would own its answer unless responsibility is handed over explicitly.
Two coordinators can owe answers to two distinct requests about one ticket.
For unsolicited project updates, designate one coordinator per user and
project to avoid duplicate DMs. Keep direct replies and later follow-ups
on their respective routes under the [communication spec](../SPECS/WINGMAN.md#communication).
Share the authorized ticket context and file versions with the team. The
user's private DM history stays scoped to that user and coordinator.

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

## First decision to settle

When a coordinator receives a clear instruction that changes a project
already underway, which changes can it commit immediately? A starting
point is to allow routine additions within the project's mandate, give the
project manager authority over sequencing and staffing, and ask the user
to resolve incompatible outcomes or approve an expanded mandate.
