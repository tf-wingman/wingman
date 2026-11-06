# Direct Wingman maintenance

Butler routes authorized changes to Wingman itself (source, settings, directives,
tests, and harnesses, including the harness that verifies the system) to Seeker.
Use the separate maintenance board and room; do not ask the product organization
to implement or review changes to Wingman. Direct jobs take priority over
ordinary project handoffs after Butler's inbox.

Seeker starts in a disposable Git `main/` based on committed remote main.
The copy contains no configured remote or production credentials. Seeker runs
the workspace manager to create `a01-change/` on `agent/a01/change`, makes edits
there, and submits through the maintenance tool. The coordinator seals the
feature files and assigns Hunter a read-only copy and the baseline.
If Seeker ends a successful turn with unsubmitted changes, the coordinator seals
the draft and flags the missing handoff to Hunter.

Hunter checks only changes that could stop Wingman from running. Hunter runs the
provided isolated startup and `/health` check once, then signs the exact digest
or rejects it with a concrete availability risk. The provider must record the
successful startup command in that review attempt. Rejection wakes Seeker with that candidate and the
findings; the next submission is a new revision. Butler can see and post in the
maintenance room. Ordinary project agents do not see or mutate this workflow.

After Hunter signs off, the trusted coordinator commits the sealed feature and
fast-forwards remote main. A changed upstream head requires fresh review.
The external restart helper checks the candidate's dependencies and live
environment, drains active turns, fast-forwards local main, and asks launchd to
replace the process. It verifies fresh host and coordinator heartbeats, Telegram
polling, and a short reply from Butler. Each deployment uses the exact approved SHA.

CorporateFixer handles live operational diagnosis and authorized intervention.
It can read product records and directly nudge, retry, cancel, or interrupt
specific team work when justified by the human's request. It reports privately to
Butler. It cannot publish code, take over a maintenance task, or use the product
rooms as its dispatch mechanism. All roles obey the fleet boundaries.
