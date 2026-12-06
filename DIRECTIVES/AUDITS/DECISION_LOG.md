# Implementation decisions

## 2026-12-06 — Follower replies and Task updates

**Context.** Formation delivers Task updates to followers such as the Project
Manager. A follower consumes those notices without taking an Assignee, Tester,
or Fixer turn. Automatically appending every follower reply to the Task would
turn routine acknowledgements into new notices for other followers.

**Decision.** Save a follower turn's final reply in its Conversation. Do not
automatically append that reply to the Task or send it to chat. When the
follower has a meaningful Task update, it explicitly calls Formation's API.
When it needs to contact the Commander, it explicitly uses Hangar's chat API.
The harness supplies these API instructions with the notice. An acknowledgement
requires neither call.

**Rationale.** This prevents acknowledgement loops and unnecessary user messages.
It also separates observing Task progress from performing a worker role:
notice delivery and a follower's reply cannot advance the Task lifecycle.
Assignee, Tester and Fixer outputs continue through the existing durable
Conversation-to-Formation outcome path.

**Failure handling.** Retain follower timeouts, safety errors and other errors
in Conversation and report the notice's delivery state. They do not become
worker outcomes. Uncertain native delivery remains held for inspection rather
than being blindly replayed.

The Commander delegated this decision during implementation. This entry records
that decision; it does not approve the separate proposed first-PM-request or
worker-question relay workflows.
