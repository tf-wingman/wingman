# Butler delegation, escalation and reporting audit

Date: 2026-11-15

Source baseline: `f5f4b13` (the revert of read-only SSH guidance; its tracked
source tree matches `4fffaac`). This is an investigation record and design
discussion, not an approved implementation plan or a new agent directive.

## Scope and expected behavior

The human expected Butler to obtain information from multiple fleet nodes and
report a consolidated answer. Three possible routes were considered:

1. Butler creates tasks for agents on the relevant hosts, receives their
   findings and reports to the human.
2. CorporateFixer receives an operational investigation and determines how to
   obtain the missing evidence, potentially using SSH.
3. Butler asks each node's Ego and consolidates their replies.

Hardware specifications were the triggering example. The underlying question
is general: how does a human request become delegated work, and how do the
results return through the chain of command?

The workflow investigation was read-only. No implementation, task dispatch,
new model request, restart or deployment was performed for this audit. Sources
included the current harness, runtime, adapters, task contract, tests and
previously inspected request/session records. Private host details, raw runtime
records and session identifiers are excluded from this document.

## Conclusion

The primitives for task execution exist, but the end-to-end coordination
workflow is incomplete. Butler has no explicit delegation policy for ordinary
investigations, CorporateFixer has no automatic escalation trigger, and Ego is
intentionally outside Butler's task system. Most importantly, task completion
does not automatically resume Butler or produce a consolidated follow-up in
the originating human conversation.

A successful model turn is currently treated as a completed human request,
even when its text reports missing information. This lets a partial answer end
the workflow without generating an operational failure or escalation.

## Observed request behavior

The inspected Butler request used OpenCode with `gpt-6.1-sol` and medium
reasoning effort. Its relevant tool sequence was:

```text
Human request for fleet information
  -> wm_cluster(details=true)
  -> local uptime command
  -> partial human-facing answer
```

There were no `wm_tasks` or `wm_dispatch` calls for that request. Missing remote
CPU models, GPU details and host uptimes were described as unavailable through
cluster telemetry. No worker execution failed in this chain: delegation was
never attempted. A read-only Tasks listing during investigation contained no
task for the fleet-information request.

Earlier diagnostic requests established that node-local coding sessions could
execute ordinary hardware commands, and that Butler could use native shell
tools to obtain remote information when explicitly directed. Those diagnostics
preceded this read-only workflow audit; they were not newly dispatched here.
They demonstrate capability, not a functioning autonomous delegation workflow.

The evidence establishes which tools were called. It does not establish the
model's hidden reasoning or prove that one sentence caused its choice.

## Findings

### 1. Butler's delegation rule covers builds, not general investigations

In `backend/src/wingman/agents/session.py`, `charter()` tells Butler to create a
project and ProductMaster task for a build request. It also tells Butler to use
Tasks for project status questions. There is no equivalent instruction to
delegate when a non-build request requires observation on another host or when
an initial lookup lacks requested evidence.

The tools permit Butler to create and dispatch tasks, so this is a missing
decision policy rather than an inability to call those tools. Delegation is
left to model discretion. The README advertises investigation as a use case,
but the harness only specifies a concrete entry path for builds.

### 2. CorporateFixer is assigned work, not an automatic supervisor

The same harness describes CorporateFixer as diagnosing and repairing an
assigned operational or integration problem. `NodeRuntime.schedule_once()`
dispatches existing ready tasks and tasks awaiting review. It does not create
CorporateFixer work when an answer is incomplete, a task becomes blocked or an
execution fails. Service startup does not install a separate fixer monitor.

CorporateFixer therefore cannot take over without an explicit task assignment.
The role name does not imply a continuously running escalation process.

### 3. Ego is deliberately separate from the task hierarchy

`backend/src/wingman/application/direct.py`, `direct_charter()`, explicitly
keeps Ego and its human-owned Minions outside Tasks and cluster task-agent
infrastructure. `wm_dispatch` and the dispatch API accept planning, execution,
repair and research roles, but not Ego.

There is no Butler tool for asking a peer Ego and collecting its response.
Discord `@here` produces independent bot conversations; it does not establish
parent/child work or a result aggregator. Bot-authored messages are ignored by
ingress, so Butler does not automatically ingest other bots' replies.

Supporting delegated Ego work would require an intentional ownership and
context design. Reusing a personal human conversation would not preserve the
current isolation contract.

### 4. Task execution has no automatic return path to Butler

In `backend/src/wingman/application/runtime.py`:

- `dispatch()` requires an existing canonical task and chooses an execution host.
- `execute()` starts background work and returns acceptance, not the final result.
- `work()` records progress/evidence through Tasks and handles execution failures.
- `schedule_once()` advances ready tasks and independent reviews.

None of these paths resumes Butler when delegated work reaches a terminal or
blocked state. There is no durable association joining the originating human
request, its child tasks and the eventual follow-up delivery. Task parent IDs
already exist, but do not by themselves provide that conversation association.

The common harness instructs an agent to end its turn after a handoff rather
than poll. Without an event-driven continuation, this leaves coordination
unfinished. Prompting Butler to delegate would address only the first half.

### 5. A returned answer completes the request regardless of coverage

`NodeRuntime.answer()` marks a normal model return as a completed chat request.
It does not track requested evidence, outstanding child tasks or whether the
answer is merely an acknowledgement. `SurfaceHub.process()` sends that reply
and marks the incoming surface message sent; it has no task-completion follow-up
route.

Consequently, an answer saying remote information is not reported is not a
runtime error and does not trigger escalation. Technical success of the model
turn is being used as a proxy for fulfillment of the human request.

### 6. Operations fit awkwardly into the existing project workflow

The independent Tasks contract requires a project, criteria and test cases for
each task. `NodeRuntime.work()` executes in the configured project root plus
the task's project ID. The default Worker charter is implementation-oriented.

These requirements support traceable project delivery, but the current harness
does not explain how to represent a short fleet investigation. There is no
defined operations-project convention or lightweight delegated-query path.
This is design friction, not a proven reason for this particular model choice.

### 7. Tool wording creates avoidable SSH ambiguity

The `wm_dispatch` description includes "No SSH or direct coding-agent
subprocesses." `DIRECTIVES/SPECS/DISTRIBUTED.md` says HTTP replaces SSH launchers
in the running system, while SSH remains an installation and operations tool.

The intended distinction between dispatch transport and permitted operational
inspection is unclear in the agent-facing wording. Native shell access was
not technically blocked in the earlier explicit diagnostic. The audit cannot
attribute the observed decision solely to this wording.

`wm_cluster` is currently optional, defaults to node names and exposes basic
coordination metadata only when requested. It does not perform host diagnostics.
Making its telemetry richer would not repair the missing delegation and return
paths. The earlier session/cwd resume failure is also a separate issue from
Butler choosing to end with a partial answer.

## Design discussion; no changes authorized by this audit

The closest fit to the existing architecture is:

```text
Human -> Butler -> assigned task agents -> evidence and review
                     |                         |
                     +-> bounded fixer work    +-> Butler -> original human chat
```

Candidate improvements, subject to a separate implementation decision:

1. Define Butler's delegation policy for research, investigations and operations,
   including when missing evidence requires further work rather than a final answer.
2. Assign observation work to agents on the relevant hosts. Routine operations
   should not require product and technical planning stages merely to get started.
3. Persist the originating request/conversation route and its associated tasks.
   Reuse task parent relationships where appropriate; avoid a second task database.
4. Resume Butler from durable task state changes, with deduplication, restart
   recovery and bounded deadlines. Distinguish an initial acknowledgement from
   final fulfillment. Butler consolidates evidence and explicitly reports unresolved
   hosts or failures through the original surface.
5. Assign bounded CorporateFixer work for actionable failures or blocked evidence
   collection. Define authority and retry limits rather than recursively spawning
   fixers or treating every absent telemetry field as an incident.
6. Preserve Tasks authority, lease fencing, ownership and independent review.
   Decide how operations are represented before adding a separate query mechanism.

An Ego delegation path is another possible design, but would need dedicated
delegated contexts and explicit caller/result routing. Keeping human Ego/Minion
contexts separate and using task agents is the smaller architectural change.

These suggestions are general orchestration changes. They do not propose a
hardware-specific tool, mandatory cluster lookup or reinstatement of reverted
SSH guidance. A service restart alone cannot supply the missing workflow.

## Validation gap and proposed acceptance scenarios

Existing runtime tests exercise routing, deduplication, leases, role boundaries
and review scheduling. They do not establish that a natural-language fleet
investigation creates delegated tasks and later returns a consolidated answer.
No tests were run for this read-only investigation.

Before any future implementation is considered complete, verify:

- A multi-host investigation produces host-assigned work and an evidence-based
  consolidated reply in the originating conversation.
- Missing evidence triggers appropriate further investigation or explicit partial
  resolution, rather than silently marking an acknowledgement as fulfillment.
- Blocked execution can generate a bounded specialist assignment and report back.
- Completion and delivery survive restart without duplicate dispatch or reporting.
- Concurrent requests cannot mix results or send them to another conversation.
- Human Ego/Minion isolation, existing build planning, lease fencing and independent
  review continue to work.

## Source references

Paths below are relative to this repository unless stated otherwise.

- `README.md`: advertised project delegation and investigation use cases.
- `AGENTS.md`: architecture, ownership and independent review constraints.
- `DIRECTIVES/SPECS/AGENTS_AND_INTERFACES.md`: role policies, optional fleet lookup,
  Ego ownership and adapter routing.
- `DIRECTIVES/SPECS/DISTRIBUTED.md`: HTTP task dispatch and SSH operations wording.
- `backend/src/wingman/agents/session.py`: `TOOLS` and `charter()`.
- `backend/src/wingman/application/runtime.py`: `answer()`, `dispatch()`,
  `execute()`, `work()` and `schedule_once()`.
- `backend/src/wingman/application/direct.py`: `direct_charter()` and `DirectRuntime`.
- `backend/src/wingman/interfaces.py`: `SurfaceHub.process()` and delivery lifecycle.
- `backend/src/wingman/api/app.py`: background service startup.
- `backend/src/wingman/api/models.py`: supported dispatch and execution roles.
- `backend/tests/test_node_runtime.py`: runtime mechanics coverage.
- Independent sibling Tasks repository, `backend/src/wingman_tasks/domain/models.py`:
  `TaskCreate`, including required project/evidence fields and existing parent IDs.
