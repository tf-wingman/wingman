# Wingman pillar review for a distributed factory

**Proposal for discussion.** Keep one product and monorepo. Keep Formation
as the name for project coordination. Give it five internal pillars and add
four capabilities shared by the whole factory. Together with the six other
agreed pillars, that makes **15 logical modules**. Several should initially
be ordinary Python modules running in the same process. The
[seven-pillar specification](../SPECS/WINGMAN.md#module-boundaries) remains
the agreed baseline.

## How to draw a boundary

A pillar should own a decision that callers can rely on, the durable facts
needed to make it, and the rules for changing those facts. A useful test is
to stop one module and ask what another can still truthfully report. A dead
worker can remain the recorded assignee after its execution lease expires. A healthy worker
can produce unacceptable work. An accepted report can still be awaiting
delivery. Each statement has a different source of truth.

Creating a network service for every such distinction on a laptop would
add failure modes. Collocating modules is cheap. Repairing two writers
that disagree about who owns a task is expensive. Specify the writer and
its invariant before choosing storage, transport, or deployment.

## Split Formation into five pillars

| Pillar | Decision and authoritative state | Why it deserves a boundary |
| --- | --- | --- |
| **Projects** | What outcome is commissioned, by whom, and under which version of the brief? Owns project identity, scope revisions, milestones, and references to deliverables. | A campaign can change scope while thousands of tasks exist. Record the change once and let affected tasks explicitly adopt the revised brief. |
| **Tasks** | What unit of work is requested, what blocks it, and who currently has the right to act on it? Owns the task revision, definition of done, dependency conditions, questions, progress, and current claim generation. | Each dispatch must match the agent assigned to the active role. An execution lease can expire and a run can retry under the same identity. Replacing the assignee requires a linked new task. |
| **Workflows** | Which steps belong to a repeatable process and what happens next? Owns versioned definitions, workflow instances, branches, joins, and durable waits for answers, deadlines, or reviews. | A quarterly audit can pause for days and resume on a different worker. A one-off task can run directly. A workflow requests tasks and consumes their outcomes through the same interface as a coordinator. |
| **Scheduling & Admission** | Of the eligible requests, which should start next, at what time, and within whose allocation? Owns schedules, due occurrences, priorities, fair sharing, backpressure, and expiring admission offers. | An urgent small project should get a turn even when a large campaign creates a million ready items. A scheduling offer expires. Tasks remains the authority that commits its claim. |
| **Review & Acceptance** | What exact output was checked, against which criteria, and who accepted or rejected it? Owns evidence references, reviewer decisions, exceptions, and invalidation against a new revision. | Passing a software build, reconciling a set of accounts, and approving campaign copy require different evidence. All need a decision tied to an identifiable result. Retryable attempts can be recorded while the task is active. Further work after a terminal outcome gets a linked new task. |

Four ownership rules matter at the interfaces:

1. Tasks owns the executable dependency checks. Workflows owns its branching
   rules and requests changes through Tasks. A ready list, dashboard, or
   notification can be stale. Tasks rechecks the relevant revisions and
   prerequisites when granting the claim.
2. Scheduling owns the clock. A workflow records why it is waiting and
   requests a wake-up with a stable occurrence ID. A timer merely wakes
   the workflow to recheck its state. A late timer after cancellation has
   no authority to reopen work.
3. Review owns the decision. Tasks applies it only if the task criteria
   and submitted artifact revision still match. A workflow waiting for
   accepted children advances only on those decisions. A child exiting,
   failing, or being cancelled has its own outcome.
4. Work travels through Formation tasks. A broadcast can wake observers
   and a queue can wake a claimant. Neither mechanism grants ownership.
   Direct human DMs and node-local coordinators keep their existing roles.

## Add four factory-wide pillars

| Pillar | Owns | Boundary with neighboring modules |
| --- | --- | --- |
| **Fleet & Placement** | Node registration and identity binding, capabilities, health, advertised capacity, draining, compatible placement, and node-slot reservations. | Scheduling chooses *which work gets a turn*. Fleet chooses *where it fits*. The node validates its reservation and local resource limits before launch. A fleet heartbeat describes a host, not the state of every process on it. |
| **Run Supervision** | Run and attempt identities, launch receipts, the execution workspace, process limits, cancellation, checkpoint references, reconciliation and cleanup. | Harness decides what context to run. Connectors speak provider protocols. Supervision owns the observed lifecycle even if either crashes. An urgent stop targets the intended run or explicitly named agent scope. Record requested, acknowledged, and confirmed stopped separately. |
| **Identity & Access** | Human, agent, and service principals, delegated authority, trust between nodes, project grants, revocation, and the policy for high-impact actions. | Conversations resolves a platform sender using the agreed node-local mapping. The harness owns the agent's role and instructions. Resource owners enforce access on reads, writes, and retrieval. An agent's prompt cannot grant access to another project's files, DM transcript, or confidential hive knowledge. |
| **Usage & Budgets** | Metered usage, project or tenant spending limits, reservations and settlement, and attribution by run, provider and project. | Scheduling asks whether work can be admitted and Fleet checks physical capacity. A free host cannot authorize extra spend. Reserve bounded allowances before execution and settle against measured usage. Define behavior for delayed usage and providers that cannot enforce a hard ceiling. |

Principals and node identities can outlive any particular process. A
coordinator still belongs to its node and keeps its own DM relationships.
A master coordinator can request cross-node work through Formation. Fleet
placement addresses infrastructure capacity and health.

### Keep the six other pillars focused

| Existing pillar | What changes at factory scale |
| --- | --- |
| **Communication adapters** | Report transport outcomes to Conversations. A slow chat platform can delay a reply without tying up an execution slot or rerunning a completed turn. |
| **Conversations** | Maintain order per user–coordinator pair, originating DM, last-used DM, and delivery record. Distinct messages with identical text remain distinct. A transport retry of one recorded operation retains its operation ID. |
| **Agent harness** | Own reusable templates, instance identities, instruction revisions and turn assembly. Record the effective definition on the run. One million registered identities, live sessions and active model calls are three different capacity measures. |
| **Coding-agent connectors** | Report provider capabilities and the observed outcome of start, resume, stream and interrupt. An unknown launch outcome must be representable. Keep provider tokens and protocol details at this boundary. |
| **Hive Memory** | Keep shared learnings, provenance, applicability and tentative user vocabulary. Retrieve a bounded set relevant to the current principal, project and turn. Shard the index and propagate corrections to derived entries. Preserve source restrictions when extracting or reindexing knowledge. A DM transcript stays in Conversations. |
| **Files** | Store and index uploads and generated documents. Give submitted evidence an immutable version reference. Transfer file bytes directly between authorized storage and workers. Pass small references through tasks and events. Files can serve a document before its search index catches up. |

### Shared infrastructure and later splits

- **Event delivery and read models.** Write an event or outbox entry with
  the authoritative change. Carry an event ID, entity key, revision and
  causation ID. Consumers checkpoint, replay and tolerate repeated delivery.
  Search, dashboards, briefings and metrics can be rebuilt from their source
  records. Raw CLI output has different volume and retention from the audit
  trail of claims, decisions and external actions. Broker selection is open.
- **External actions.** Before enabling capabilities such as publishing a
  campaign or submitting a financial order, give authorized effects a
  durable operation ID that survives attempt replacement. Record intent,
  bind approval to the precise action, and reconcile destination receipts.
  A crash after submission can leave the outcome unknown. If the destination
  supports neither idempotency nor lookup, quarantine the operation for
  human reconciliation. Repeating an uncertain action can cause harm even
  when every internal task write is correctly fenced. Enforce this at the
  credential and execution boundary so a CLI cannot bypass it. Promote this
  to a separate **External Actions** pillar when Wingman takes responsibility
  for real external commitments.
- **Workspaces and datasets.** A mutable execution workspace belongs under
  Run Supervision. A published input or output belongs in Files. If clients
  need reproducible table snapshots, record-level access and lineage across
  transformations, design a Datasets pillar then. An audit can start with
  versioned files. Software, audit and marketing can each supply workflow
  and evidence policies within the same factory.
- **Operations.** Supply per-cell health, queue age, saturation, oldest
  unresolved stop, audit lookup, drain and restore. Keep operator queries
  separate from the control path and enforce the same authorization. The
  command to drain a node still goes to Fleet.

## One assignment through failure

Consider an audit campaign that must reconcile 10,000 account groups.

1. Projects records the scope revision. Workflows records the input
   snapshot and creates bounded batches of child tasks. Each names an
   input version, expected output, and review requirement. It can resume
   fan-out with the same child keys after a restart.
2. The assignee requests its eligible work. Scheduling obtains a budget reservation
   and a compatible placement offer. Tasks makes a conditional claim
   against the current revision and records a new claim generation and
   dispatch intent together. Grant the launch only for a valid offer.
   Release unused reservations on conflict or expiry. Independent services
   need expiring reservations and reconciliation across these steps.
3. The node supervisor accepts the launch under a stable attempt ID,
   validates resources, and starts the connector. Suppose it loses the link
   immediately afterward. The coordinator records an uncertain attempt.
   On reconnect the supervisor can report whether that ID launched. A
   new attempt for the same assignee may run while the old process still
   exists. Every authoritative progress or completion write checks the
   generation. An old attempt may preserve evidence for inspection.
4. The worker submits file versions and reconciliation totals. Review
   records the independent decision for those exact inputs, outputs and
   criteria. A replaced spreadsheet invalidates the earlier decision for
   the new submission. The parent can accept a partial campaign only if
   its recorded criteria permit exceptions and identify them.
5. The coordinator relays the accepted outcome through Conversations. If
   Discord is unreachable, delivery can resume later. Updating a dashboard,
   sending a message and completing the audit have separate receipts.

## What a million concurrent agents costs

At 1,000 concurrent agents per host, 100 hosts means 100,000 concurrent
agents. 1,000 hosts means one million. Size the workload in active processes,
simultaneous provider requests, bytes, and state transitions. The following
are illustrative assumptions, not benchmark results.

| Assumption at the upper target | Implied demand | Design consequence |
| --- | --- | --- |
| Each active agent sends one heartbeat per 10 seconds | 100,000 heartbeats/s | Track local processes on each node. With one node summary every 10 seconds, 1,000 nodes produce about 100 summaries/s at the fleet layer. Lease renewals, exceptions and run transitions still consume bandwidth. |
| Each active attempt lasts 5 minutes on average, at steady state | About 3,333 starts/s and 3,333 completions/s, before claims, reviews and retries | Partition ownership and dispatch. Batch where latency permits. Test a large project monopolizing a partition as well as thousands of small projects. |
| One in ten agents streams model output at 20 tokens/s | 2 million output tokens/s, before input tokens | Measure provider quotas and inference capacity independently of worker slots. An agent waiting for human input and an agent actively generating tokens have different costs. |
| Each active process emits 1 KiB/s of output | About 0.95 GiB/s or 80.5 TiB/day before replication | Bound streaming buffers, keep detailed logs off the coordination write path, and retain business decisions separately. |
| Each active agent consumes 512 MiB of resident memory | 500 GiB per host at 1,000 agents, before operating system, workspaces or caches | Advertise measured capacity and apply admission limits. Waiting for human review can release compute. Provider quotas and rate limits may bind first. |

**Deployment shape.** Start with one local authority and SQLite. For multiple
hosts, keep authoritative task claims behind a shared service. At larger
scale, divide the fleet into *cells*, each with a bounded set of nodes, work
partitions, schedulers, and a replicated write authority. Route each task
to one owning partition. Use project locality by default and subdivide a
very large campaign by work package. Partitioning solely by project would
put its entire fan-out on one writer.

A small cluster directory can map partitions to owners and hold slowly
changing policy. Keep per-turn progress, file bytes and telemetry off that
path. A large parent can collect bounded rollups of accepted batches.
Cross-cell dependencies carry versioned outcomes and wait for confirmation.
Use per-project fair shares, provider limits, capped fan-out and backoff with
jitter to avoid retry storms. Give cancellation and operator controls
capacity even during overload. Grant each cell bounded slices of the shared
budget so each token reservation can be settled locally. Cap the sum of
outstanding grants and reconcile unused allowances before redistributing them.

**Partition behavior.** Keep local DM interactions available with local
history on a disconnected node. Shared file availability depends on the
cached version and access policy. A node can buffer observations or continue
authorized offline work within an explicit allowance. Exclusive assignments,
revocations and budgets requiring fresh authority must wait or use valid
preallocated grants. Fence the old writer before promoting a standby. A
two-node partition requires a witness or confirmed fencing for safe automatic
takeover. An agent cannot infer revocation or confirmed process exit from a
missed heartbeat. Restoring a cell must also restore or reconcile claim
generations, budget reservations, review decisions and referenced file versions.

SQLite is a reasonable local store and can remain the node's journal.
Evaluate a replicated transactional store for shared claim partitions when
failover objectives or measured writer contention require it. Define a
maximum acceptable loss of acknowledged writes and a recovery time for each
class of state. Restore claims, review evidence and document bytes together
in a drill. Search indexes and dashboards can lag and be rebuilt. Sensitive
projects can require an isolated worker pool, per-attempt credentials, and
restricted outbound access. A workspace directory alone cannot enforce that
boundary against a running process.

## Evidence from the research portfolio

I screened the portfolio inventory and feature comparison, the nine-project
task study, and the focused T3 Code report. I read selected individual
assessments for the mechanisms below and spot-checked source in the six
top-level checkouts present. The inventory lists 56 unique upstreams across
its two main studies. T3 Code has a separate focused assessment. The saved
reports describe their own pinned revisions, which can differ from the local
source checkout. The references below point into the sibling research
checkout at revision `5be6846d72a6bd9691cafc70ae92ad98819fa576`.
This review did not run candidates or establish production capacity.
[Inventory](../../../research/REPOSITORY_INVENTORY.md),
[portfolio comparison](../../../research/generic/assessments/FEATURE_MATRIX.md),
[task study](../../../research/task-management/COMPARISON.md).

| Research finding | Design implication |
| --- | --- |
| Beads has conditional claims and leases, but the named-claim and ready-selection paths differ. Beads Viewer computes recommended work from a snapshot. Backlog.md's edit locks protect edits. | Tasks must apply the same eligibility and ownership predicate across all writers, including direct claims and administrative entry points. [Beads](../../../research/task-management/beads/assessment/ASSESSMENT.md), [Beads Viewer](../../../research/task-management/beads-viewer/assessment/ASSESSMENT.md), [Backlog.md](../../../research/task-management/backlog-md/assessment/ASSESSMENT.md). |
| Agent Swarm's assessment found stronger recovery and execution fencing in workflows than in ordinary ticket updates. Its local workflow recovery code reconstructs branch decisions and waits. SuperPlane distinguishes work orders, workflow traversals, runner tasks and fleet admission. | Workflows warrants its own state. Task writes still require generation checks even when workflow recovery is sound. [Agent Swarm task study](../../../research/task-management/agent-swarm/assessment/ASSESSMENT.md), [SuperPlane](../../../research/superplane/assessment/ASSESSMENT.md). |
| OpenRig's durable seat survives a change of occupant. Scion separates the coordinating Hub from brokers that provision and reconcile remote runs. AX distinguishes workspace records from the execution substrate's observed state. | Agent identity, placement and actual execution have different lifetimes. A node supervisor must be able to report what actually ran. [OpenRig](../../../research/openrig/assessment/ASSESSMENT.md), [Scion](../../../research/scion/assessment/ASSESSMENT.md), [AX](../../../research/ax/assessment/ASSESSMENT.md). |
| Paperclip's native path versions completion contracts and supports an optional review bound to an output revision or hash. Ralph Orchestrator distinguishes a closed prerequisite from a failed terminal task. gstack preserves findings and identifies the reviewed tree. | Task closure, parent completion, reviewer independence and accepted evidence need distinct rules. The same rule can bind an audit to a dataset revision. [Paperclip task study](../../../research/task-management/paperclip/assessment/ASSESSMENT.md), [Ralph Orchestrator](../../../research/ralph-orchestrator/assessment/ASSESSMENT.md), [gstack](../../../research/gstack/assessment/ASSESSMENT.md). |
| Rust Agent Mail has ordered delivery and replayable receipts. Hcom imports cross-machine messages into node-local stores. Agent Deck's Telegram bridge distinguishes a timeout after acceptance from an unaccepted send. T3 Code persists command receipts and queued effects. | Notifications can be replayed while a task retains one writer. Status messages, accepted work and external effects each need their own evidence. [Rust Agent Mail](../../../research/task-management/agent-mail-rust/assessment/ASSESSMENT.md), [Hcom](../../../research/hcom/assessment/ASSESSMENT.md), [Agent Deck](../../../research/agent-deck/assessment/ASSESSMENT.md), [T3 Code](../../../research/t3code/assessment/ASSESSMENT.md). |
| Nasiko distinguishes the calling agent from the user on whose behalf it acts and attributes provider use. Paperclip has budget admission and spend accounting. | Delegation needs an accountable principal. A scheduler's concurrency limit cannot enforce a monetary budget across several providers and nodes. [Nasiko](../../../research/nasiko/assessment/ASSESSMENT.md), [Paperclip](../../../research/paperclip/assessment/ASSESSMENT.md). |

| Direct source check at the local revision | Evidence |
| --- | --- |
| Agent Swarm, `6aff700f53755cb71bd6a1aa2e2fa1da9586b892` | Recovery distinguishes runs, waits, approvals and child fan-outs. [Workflow recovery, line 57](../../../research/agent-swarm/repo/src/workflows/recovery.ts). |
| Multica, `3c5c8b245359b9b8e913a47f97211f2a3426f149` | Stale runtime cleanup rechecks liveness and bounds the work per sweep. [Runtime queries, line 286](../../../research/multica/repo/server/pkg/db/queries/runtime.sql). |
| Gas Town, `466aa41c83ee73b1fa0eb79eb9d172fb1eca9476` | Worktree validation checks the Git directory behind a workspace before use. [Integrity check, line 30](../../../research/gastown/repo/internal/worktree/integrity.go). |
| Orca, `0e25b0e22bf331fda82e470585df58eeef848d6b` | Unsettled delivery receipts are recovered as unknown. [Delivery receipts, line 113](../../../research/orca/repo/src/main/external-conversations/external-conversation-delivery-receipts.ts). |
| Paperclip, `46fb933b0155d183ce64a8bdc4950d1b58c926f6` | A task-scoped transaction compares completion-contract revisions and hashes. [Completion contracts, line 179](../../../research/paperclip/repo/server/src/services/native-runtime/completion-contracts.ts). |
| T3 Code, `028da988b69c39ee4d5a7f2c8d06abf7a8c7cfb2` | The command path applies stored events, enqueues effects and records the command receipt. [Event sink, line 874](../../../research/t3code/repo/apps/server/src/orchestration-v2/EventSink.ts). |

## When to build each boundary

| Stage | What to exercise | Evidence that warrants the next change |
| --- | --- | --- |
| **One PC** | Keep logical owners in one deployable backend. Run one project, a coordinator, a worker and a reviewer through a task with a versioned input and accepted output. Crash after file submission and after answer generation. | Read the task history, identify exactly what ran and what was approved, and deliver the stored answer without repeating the work. |
| **Two to ten nodes** | Introduce node supervision and placement, project permissions, scoped spending limits and authority failover. Disconnect the assignee, stop its attempt, create a linked task for a replacement agent, and deliver a late result from the old attempt. | Prove one valid claim, rejection of stale mutations, correct treatment of an uncertain effect, and continuous local DMs. Restore from backup and retrieve the precise reviewed file. |
| **One busy cell** | Load-test mixed projects, unavailable providers, slow reviewers and a hot parent with many children. Measure queue age by project, claim latency, orphaned runs, unconfirmed stops, budget exposure and output bandwidth. | Split bottlenecks using measurements. We need a measured safe concurrency per node and per cell before promising a cluster size. |
| **Many cells** | Add partition ownership transfer, local admission allowances, aggregate reporting, independent upgrades and rehearsed disaster recovery. Test an entire cell loss while others are busy. | Healthy cells keep serving. Rejoining cells cannot issue stale grants or accept obsolete results. Financial or other irreversible destinations pass an uncertain-outcome recovery drill before receiving real authority. |

The next design decision is the claim-to-acceptance contract. Write it for
one task, two competing attempts by its assignee, one disconnect and one changed
output revision. That exercise can establish the module interfaces on a
laptop before the fleet exists.
