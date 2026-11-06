# Architecture contract

## Persistence and files

Python service, SQLite WAL on the Mac, FastAPI HTTP bound to loopback, static HTML/CSS/JS tracker.
No cloud hosting: the coordinator owns Codex processes locally and through SSH on the remote worker.
SQLite under ~/neuralForge/wingman/ProjectTracker is authoritative for projects, tickets,
agents, inbox jobs, attempts, questions, comments, rooms and Telegram outbox.
Project directives are canonical versioned SQLite rows projected into each project's DIRECTIVES/.
Room history also exports to Communication/Room1 and Room2 for human inspection.
Do not share a SQLite database over a network filesystem. Remote Codex tool calls return over
the owned SSH JSONL channel to the coordinator; only it opens the database. Remote source is
authoritative on its execution host. Canonical directives/room history mirror through a validated,
serialized SSH file writer; no controller database, Telegram secret or Codex auth is copied.

## Agent runtime

One owned Codex app-server per host over JSONL with initialize/initialized and experimental
dynamic tools. The remote worker's server uses strict pinned-key SSH and an owned launcher that kills
its Codex process group when the channel closes. Each host uses its own existing Codex login.
Each logical agent has a persistent thread; independent worker instances have independent threads.
The service routes durable inbox messages to idle agents, never overlaps two turns for one agent,
and caps concurrent turns globally and per host. New projects and all their agents inherit
remote placement; existing rows migrate to explicit Mac placement without changing thread IDs.
Butler and ProjectMaster stay on Mac. Defaults: eight total, Mac two, the remote worker six, with one
Mac slot reserved for Butler. Offline-host work stays queued with visible health errors, without
automatic relocation. SSH hosts reconnect automatically after a drop or startup failure, retrying
after 5, 10, 20, 40 and then 60 seconds indefinitely. A replacement must complete initialization,
model discovery and mirror synchronization before scheduling resumes. The old transport and its
job tasks close before interrupted claims are requeued, with a side-effect inspection warning
and the existing three-execution-attempt cap. Offline connection attempts do not consume job
attempts. Loaded-thread caches are invalidated only for that host; durable thread IDs are resumed.
Callbacks from replaced clients are rejected. No automatic mid-turn host migration occurs.
Actor identity and turn completion are scoped to the execution host.
Agent-to-agent messages are durable Room1/Room2 entries plus targeted
inbox jobs; room-only posts do not wake every participant and create feedback storms.
For concurrency greater than one, reserve one slot for Butler so long worker turns cannot
starve incoming human messages. The total turn cap still applies.
Provider turn completion is transport completion, never ticket or project acceptance.
Only explicit ticket results with evidence move work to review; TestMaster/TechMaster acceptance
is needed for done. ProductMaster's product DoD gates final delivery.

Agents get identity-bound tools for registry reads, document reads/writes, project creation,
message delivery, questions, ticket planning/claim/update and Telegram delivery (Butler only).
No raw arbitrary provider RPC or hidden subagent dispatch: named Wingman roles own the work.

## Delivery and recovery

Telegram updates commit together with their durable Butler job before advancing the poll offset.
Telegram outbound messages use a durable outbox; timeout after a network send is an uncertain
outcome, surfaced rather than blindly resent. Telegram itself supplies no idempotency key.
Dynamic tool results persist by provider call ID with their mutations in the same SQLite transaction;
replayed calls return saved results. Files are written atomically and reconciled from canonical
document rows after restart. Identity, target project and ticket ownership are validated.
SQLite job claims serialize scheduler ownership. A process lock prevents two service pollers.
Interrupted jobs are recovered with an explicit prior-attempt warning; never claim exactly-once
model execution or arbitrary shell side effects. Errors remain visible and bounded retries avoid
unattended infinite loops. ProjectMaster audits stalled tickets and escalates through Butler.

## Product flow

Butler → ProjectMaster → project ProductMaster discovery → Butler questions → human answers
→ ProductMaster approved scope → TechMaster plan → specialist tickets → TestMaster verification
→ ProductMaster acceptance → Butler delivery. Existing-project follow-ups preserve project identity.
The model owns classification, product judgment, technical decomposition and implementation;
the service enforces durable state, permissions, ownership, scheduling and dependencies.

## UI design

Visual thesis: a calm graphite operations workspace, sharp typography, a single amber accent.
Content: project list and status, ticket table/inspector, rooms, agent activity, pending questions.
Interaction: quick view transitions, row hover focus, and subtle live-update indicators.
No marketing hero or stock imagery: the work and its state are the primary visual anchor.

## Sources consulted

Official Codex App Server documentation fetched November 5, 2026:
https://learn.chatgpt.com/docs/app-server
Installed executable: codex-cli 0.166.0. Generate current schemas during implementation.
Prior local research identifies delivery/handling, projection races and restart ownership as
separate concerns; this design explicitly tracks those boundaries.
