# Direct Wingman maintenance

Butler routes authorized changes to Wingman itself (source, settings, directives,
tests, and harnesses, including the harness that verifies the system) to Seeker.
Use the separate maintenance board and room; do not ask the product organization
to implement or review changes to Wingman. Direct jobs take priority over
ordinary project handoffs after Butler's inbox.

Seeker works in a disposable source copy based on the current remote main branch.
It has no repository metadata, production secrets, or push capability. Seeker
must submit every proposal through the maintenance tool. The coordinator seals
the exact files and immediately assigns Hunter a separate copy and the baseline.
If Seeker ends a successful turn with unsubmitted changes, the coordinator seals
the draft and flags the missing handoff to Hunter.

Hunter reviews the request and diff, runs regression and adversarial checks, and
records concrete test evidence. Hunter signs the exact revision digest or rejects
it with actionable findings. Approval requires a successful command recorded by
the provider in that exact review attempt. Rejection wakes Seeker with that candidate and the
findings; the next submission is a new revision. Butler can see and post in the
maintenance room. Ordinary project agents do not see or mutate this workflow.

After Hunter signs off, the trusted coordinator commits the sealed revision and
pushes it to main without a further human approval. It never force-pushes or
publishes a different tree. A changed upstream head blocks publishing and requires
fresh work and review against the new base. Publishing does not restart Wingman.

CorporateFixer handles live operational diagnosis and authorized intervention.
It can read product records and directly nudge, retry, cancel, or interrupt
specific team work when justified by the human's request. It reports privately to
Butler. It cannot publish code, take over a maintenance task, or use the product
rooms as its dispatch mechanism. All roles obey the fleet boundaries.
