# Formation backend

Run Project, Library, Task, and Scheduling and Dispatch in one Formation service. The Task module decides eligibility under a row lock. The dispatcher delivers the resulting command. Client screens read Formation projections and only mutate service config. Agents use Formation commands through HTTPS. Apply [common HTTP semantics](BACKEND_API.md), [Task history](../SPECS/FORMATION_TASK.md) and the [authoritative lifecycle](../SPECS/FORMATION_TASK_LIFECYCLE.md).

## Projects and libraries

| Route | Request | Response |
| --- | --- | --- |
| `GET /projects`, `GET /projects/{id}` | `q`, page or project ID | `{id,name,workspace,project_manager,task_count,resources:[{kind,label,reference}],library_id}`, paged on the collection. Exclude credentials from resource references. |
| `POST /projects` | `{actor,project_id,name,workspace,project_manager_id,resources:[]}` | 201 with the Project. Wingman or a Coordinator provides an absolute common workspace path and a reserved PM instance. Validate its group and unique project binding. Atomically create the project and its Project Library. |
| `GET /projects/{id}/library`, `GET /libraries/shared` | None | `{id,project_id,index_name:"INDEX.md",revision,documents_url}`, null project for Shared. |
| `GET /libraries/{id}/index`, `GET /libraries/{id}/documents` | Index or paged listing | Index returns `{revision,filename,markdown}`. A member is `{id,title,filename,hash,revision}`. Generate INDEX.md from the same membership revision. |
| `POST /libraries/{id}/documents`, `PATCH /libraries/{id}/documents/{doc}`, `DELETE /libraries/{id}/documents/{doc}` | Add `{actor,title,attachment}`, replace membership content/title with `{actor,changes}` or remove the membership. Use library If-Match. | Return `{library_id,revision,document_id,attachment}` for add/edit, or `{library_id,revision,removed_id}`. A conflicting index revision yields 412. |
| `GET /libraries/{id}/documents/{doc}` | Optional `revision` | `{id,revision,title,attachment}`. Fetch exact bytes through File Store. |

Proposed Library implementation keeps membership revisions, immutable File Store references and previous citations. One transaction advances the library index with each edit. Agents can read either index and select only useful documents. The project workspace path denotes a separate local directory on every node. An attachment is how another node receives the exact submitted bytes. Project creation makes no filesystem replication promise.

## Task commands

Task create body fields are `actor,project_id,creator_id,assignee_id,tester_id,fixer_id,related_task_ids,payload`. Creator and Assignee are required, Tester/Fixer are both IDs or both null. The actor is the creating Agent Instance. `payload` always has exactly `title,description,attachments`. Use the shared Attachment for each item. Example for a Direct Task:

```json
{
  "actor":{"kind":"agent","id":"019535d9-3df7-79fb-b466-fa907fa17f90"},
  "project_id":"019535d9-3df7-79fb-b466-fa907fa17f91",
  "creator_id":"019535d9-3df7-79fb-b466-fa907fa17f90",
  "assignee_id":"019535d9-3df7-79fb-b466-fa907fa17f92",
  "tester_id":null,"fixer_id":null,"related_task_ids":[],
  "payload":{"title":"Check the opening balance","description":"Reconcile the opening balance and cite the ledger entries used.","attachments":[]}
}
```

| Route | Request | Return or rule |
| --- | --- | --- |
| `POST /tasks` | Create body | 201 with `{task_id,entry_id,sequence,status:"created",dispatch_id}`. Atomically accept the roles, history, projection and first dispatch. |
| `POST /tasks/{id}/entries` | `{actor,kind,role?,start_dispatch_id?,conversation_ref?,payload,links?,amendment?}` | `{task_id,entry_id,sequence,status}`. Appendage payload always contains exactly `comment,attachments`. Validate metadata by entry kind below. Idempotency key protects the original update. |
| `POST /tasks/{id}/stops`, `POST /tasks/{id}/resumptions`, `POST /tasks/{id}/cancellations` | Stop/cancel take `{actor,reason}`. Resume takes `{actor,reason,interruption_entry_id}` referencing the current stop or pause. | Return `{task_id,entry_id,status,prior_phase,requested_at,stopped_at,cutoff_at,dispatch_id}` with nulls for inapplicable fields. Commander or authorized agent can stop/resume. Explicit cancellation belongs to the Commander. |
| `POST /tasks/{id}/replacements` | `{actor,reason,successor}` with fresh worker IDs, successor payload and related IDs | Return `{operation_id,old_task_id,old_status,successor_id,state}`. The project's PM authorizes it. Reserve successor workers and durable takeover input. Cancel old work and hold the successor until confirmation. Replay returns the same successor. |
| `PUT /tasks/{id}/followers/{agent_id}`, `DELETE /tasks/{id}/followers/{agent_id}` | Agent follows/unfollows by ID | `{task_id,agent_id,following}`. PM can follow project Tasks. Deliver newly accepted updates in order. A Drone can follow only its lifetime Task. |
| `POST /runtime/thread-losses` • hosting node | `{node_id,agent_id,thread_ref,observed_at,reason}` with stable event key | `{agent_id,task_id?,affected_roles,status?,entry_id?}`. Check which roles can still act, including future fix rounds. Cancel and append an explanatory history comment only if a remaining role is affected. |

Entry kinds for comments and corrections are `comment,question,answer,progress,correction,scope_amendment`. A correction identifies `links.supersedes_entry_id`. An answer can identify `links.question_entry_id`. For a scope amendment require the project's PM as actor and `in_progress` as status. Put revised effective fields in the metadata object `amendment:{title?,description?,attachments?}`. Reject a request to change effective scope after submission. A historical comment or correction cannot modify the frozen requirements.

For worker outcomes use `submitted,findings_submitted,fix_submitted,done,failed,paused,provider_safety_stop,execution_error`. Capture a specific acting role, start dispatch and source Conversation entry. A Tester’s Done or findings requires `links.evaluated_submission_id` and a test result in its comment. Fix Submitted requires `links.findings_entry_id`. Assignee or Fixer can declare Failed with a reason. A worker choosing to pause gives the reason and preserves the active phase. A provider safety stop ends the entire Task as Blocked and suppresses every pending execution. Record a timeout or other connector error with its evidence and expose the delivery condition to inspection. The audit leaves the continuation policy for ordinary connector errors open.

A Tester that accepts a correction posts this body to the Task entries route. Its idempotency key identifies this outgoing Conversation entry. The response identifies the new Task history entry. Hangar stores that returned link even if the two services run on different hosts.

```json
{
  "actor":{"kind":"agent","id":"019535d9-3df7-79fb-b466-fa907fa17fa0"},
  "kind":"done","role":"tester",
  "start_dispatch_id":"019535d9-3df7-79fb-b466-fa907fa17fa1",
  "conversation_ref":{"conversation_id":"019535d9-3df7-79fb-b466-fa907fa17fa2","entry_id":"019535d9-3df7-79fb-b466-fa907fa17fa3"},
  "links":{"evaluated_submission_id":"019535d9-3df7-79fb-b466-fa907fa17fa4"},
  "payload":{"comment":"The corrected opening balance matches all signed ledger entries.","attachments":[]}
}
```

Formation checks that the referenced submission is the Fix Submitted entry delivered for this retest and that the acting Tester owns this execution. In one transaction it appends Done, clears the active turn and updates the board projection. On a Paused Task, a resumption referencing the current pause instead queues a new start for the saved worker and phase. That worker's confirmed start restores its working phase. If a task-wide stop had interrupted a pause, releasing the outer stop first restores the original pause.

## Storage, dispatch and interruptions

1. Use `project,library,document,document_in_library,task,task_role,worker_binding,task_entry,task_attachment,task_follower,dispatch` plus lookup and operation records. Use one permanent unique `worker_binding.agent_id` across every Task and a composite reference tying each working role to its Task's binding. Several roles may share that binding. Keep Creator attribution independent. Take the membership/assignment fence before committing a new binding. Record the node, ID, label and role at assignment for historical filtering.
2. Serialize writes on the Task. Validate actor, role, source entries and current dispatch. Append the next sequence, update the current projection and persist eligible dispatches in one transaction. An entry may link to multiple ordered attachments. Publish only committed file references. Reconstruct a historical revision through its inclusive sequence. Index unique Task/sequence, assignment/role/node, project/status/updated time/ID, and Done-event time. Deliver another participant’s mid-turn comment in sequence, excluding the active worker’s own echo.
3. Normal transitions are Created → In Progress, In Progress → Submitted or Direct Done, Submitted → Testing, Testing → Done or Findings Submitted, Findings Submitted → Fixing, Fixing → Fix Submitted, and Fix Submitted → Testing. In Progress and Fixing also allow Failed. Only a current connector-confirmed start enters a new working phase. Freeze the effective requirements at Submitted. Every test and fix round carries that revision and the exact handoff entries. The same Drone in multiple roles still acts in one role per turn.
4. Persist a pause’s role, phase, handoff and reason. Resumption starts the same role with the accumulated history. On task-wide stop, persist prior state, stop entry, accepted time, cutoff and separate actual stop confirmation. Repeating an active stop preserves the original target/cutoff. Request a hard stop of active or possibly-started work. Resume only the current stop before its twelve-hour cutoff. Restore a previous pause or pending handoff as such. Fence stale outcomes. A restart scans due current stops and cancels once.
5. For replacement, reserve fresh workers in an all-or-nothing operation, stop all old roles, and suppress every old handoff. Activate the linked successor at Created after active execution is confirmed stopped. Carry progress, testing, partial fixes and immutable outputs in its initial payload. A new attempt after a safety block starts from scratch with new agents. All four terminal outcomes are final. Check same-agent role combinations when deciding whether a lost thread can affect a remaining turn.

## Board, reports and client reads

| Route | Query | Response |
| --- | --- | --- |
| `GET /board` | Optional `project_id,participant_id,role,node_id,status,updated_from,updated_until,done_from,done_until,snapshot,limit` | `{as_of,snapshot,filter_choices,lanes:[{code,label,total,items,next_cursor}]}`. Filter choices carry refs for projects, historical participants/nodes, roles and statuses. |
| `GET /tasks` | Same filters plus `lane,cursor` | Common page of cards `{id,title,project,status,active_role,active_agent,prior_phase,last_change_at}`. Order by last change descending then ID. |
| `GET /tasks/{id}` | Optional inclusive `sequence` | `{id,project,sequence,original_payload,effective_payload,roles,status,active_role,prior_phase,pause,stop,related_task_ids,successor_id,dispatch_state}`. Role rows hold agent and assignment-node refs. Stop includes issuer, prior status, cutoff, requested and confirmed times. |
| `GET /tasks/{id}/history` | Page controls, optional upper `sequence` | Page of `{id,sequence,at,actor,role,kind,payload,from_status,to_status,links,conversation_ref}`. Link to frozen submission, evaluated submission, findings, correction and related work as applicable. Preserve original author and filenames. |
| `GET /reports` | Project/participant filters, `from_date,until_date,snapshot?` | `{as_of,snapshot,from_date,until_date,daily:[{date,done_count,drill_down}],cohort_size,median_elapsed:{value,unit},status_counts:[{status,count,drill_down}]}`. |
| Common Config and Commander | Local Formation | Expose dispatch concurrency and current revision/apply state. Metrics are `project_count,working_task_count,done_7d`, daily metric `done_count`. Working means In Progress, Testing or Fixing. |

Board lanes are Queue (Created), Work (In Progress), Review (Submitted, Testing), Rework (Findings Submitted, Fixing, Fix Submitted), On hold (Paused, Stopped by User), Closed (Done, Failed, Blocked, Cancelled). Wire status codes use lowercase snake case. Apply participant, role and node as predicates on a **single assignment**. Deduplicate Tasks before counting. Unknown historical host remains null. Keep paused and stopped Tasks' saved phase visible.

At the same committed snapshot, compute seven UTC dates including today by default. Group distinct Tasks by first Done time. Compute median elapsed **seconds** from individual create-to-Done durations including pauses, with null for an empty cohort. Current status counts reflect snapshot time regardless of completion window. Include drill-down query fields and snapshot for both series. Reuse the Done buckets in Commander. A report for one day must open a board whose matching total equals that day's bar.

## Acceptance

Run each role preset and a Drone in all three roles. Race two creates sharing one Drone and verify complete rollback of the losing Task and its other bindings. Exercise two fix rounds, an unanswered pause, a stop during a handoff, both sides of the cutoff, late start/stop confirmations, safety block and successor gating. Compare an earlier detail revision against later corrections. Move a card during paging and retire its agent. Verify six lane totals, report drill-down and coherent old snapshots on both web and CLI fixture sets.
