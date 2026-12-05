# Formation–Hangar delivery protocol

Formation owns the decision to give a particular instance a turn. Hangar owns its Conversation and its lifetime coding-tool thread. One persistent WSS connection initiated by each Hangar node carries registrations, dispatch, delivery state, and stop control. The node submits results over the Formation HTTPS API. This plan implements the existing [dispatch rules](../SPECS/CODEBASE.md#dispatch-retries) and [handoff payload](../SPECS/HANGAR_API.md).

## Connection and routing

Connect to Formation at `/api/v1/runtime/nodes/{node_id}/connection`. Validate the path, registered member, cluster ID and protocol major. Use one current connection generation per node. On reconnect replace the old connection, reconcile hosted instances including idle ones, and replay unresolved dispatches by their persisted IDs. Batch registration on larger nodes. A lost socket changes reachability. It cannot erase an instance or its lifetime Task binding.

| Frame and direction | Required content | Effect |
| --- | --- | --- |
| `register` Hangar → Formation | `{type,node_id,cluster_id,protocol_major,registration_id,part,final,instances:[{agent_id,base_group,status,thread_state}]}` | Stage the snapshot by registration ID. Apply only when all numbered parts are present. Subsequent snapshots reflect spawns, retirement or a process restart. |
| `registered` Formation → Hangar | `{type,registration_id,generation,accepted_count}` | The node is available for dispatch. Recheck membership fences before selecting it. |
| `dispatch` Formation → Hangar | `{type,dispatch_id,operation,task_id,agent_id,role,source_entry_id,source_sequence,target_start_dispatch_id?,payload,handoff?,history?}` | `start` begins an eligible turn, `update` steers an existing turn, `resume` starts a new execution in the saved phase. An update always carries its target start ID. |
| `delivery` Hangar → Formation | `{type,dispatch_id,agent_id,state,observed_at,conversation_entry_id?,provider_turn_ref?,reason?}` | State is `accepted,started,delivered,uncertain,rejected`. Persist before reporting. Expose the latest state to inspection. Rejection records the binding or validation error. |
| `stop` Formation → Hangar | `{type,stop_id,task_id,agent_id,source_entry_id,target_start_dispatch_id,reason}` | Interrupt this execution or suppress it if still pending. Store the stop fence even if the start frame has yet to arrive. A stop of an unrelated Task cannot affect this Drone. |
| `stopped` Hangar → Formation | `{type,stop_id,target_start_dispatch_id,agent_id,state,observed_at}` | `confirmed` means execution was stopped or conclusively prevented. `uncertain` holds replacement or resumption pending evidence. Duplicate confirmation is harmless. |
| `notice` Formation → Hangar | `{type,dispatch_id,task_id,agent_id,source_entry_id,source_sequence,payload}` | Deliver a follower's update as an input to its agent, with the same input/retry discipline. This delivery never acquires a Task worker role or changes its status. Suppress duplicate target delivery if the follower is already receiving the same entry as active worker. |

Acting role uses `assignee,tester,fixer` on worker frames. A start for initial work carries exactly the Task payload. A review/fix start and an update carry exactly an appendage payload. On resume, preserve the source payload and handoff for the saved phase. Additional history is ordered by source sequence. Carry links and routing IDs outside these payload objects. A new start, retest, resumed execution or distinct update gets a distinct dispatch ID. Every replay of the same operation carries identical data.

## What crosses nodes for a review

Use `handoff:{frozen_scope,submission,findings,fix,intervening_entries}`. The scope identifies the Submitted entry ID and sequence, and the effective three-field Task payload at that revision. Each referenced history entry includes its source ID, sequence, kind, actor, role, exact payload, and applicable evaluated-submission/findings links. For the first test, `submission` is the Assignee's output and findings/fix are null. For a Fixer, include the evaluated submission and the finding. For a retest, include the evaluated submission, its finding, and the submitted correction. The correction is what the Tester now checks. Resumption includes any further accepted history in order. Hangar can assemble the right prompt even on a Drone's first turn.

Example of a mid-turn update over WSS:

```json
{
  "type":"dispatch","dispatch_id":"019535d9-3df7-79fb-b466-fa907fa17f94",
  "operation":"update","task_id":"019535d9-3df7-79fb-b466-fa907fa17f93",
  "agent_id":"019535d9-3df7-79fb-b466-fa907fa17f92","role":"fixer",
  "source_entry_id":"019535d9-3df7-79fb-b466-fa907fa17f95","source_sequence":12,
  "target_start_dispatch_id":"019535d9-3df7-79fb-b466-fa907fa17f96",
  "payload":{"comment":"Use the signed ledger attached to the original submission.","attachments":[]}
}
```

## Durable writes and failure recovery

1. In Formation's Task transaction, save the exact dispatch body and recipient before sending. Scheduling and Dispatch consumes committed rows, respects configured concurrency for new turns, and prioritizes stop control independently of new-turn capacity. Serialize steering by target start and Task sequence. A transient notification may wake the worker. The PostgreSQL backlog survives restart.
2. On Hangar, validate node, lifetime assignment, active role/target turn and existing stop fence. Read the authoritative Formation binding via a read projection or `GET /tasks/{id}`. Resolve ordered attachments through File Store HTTPS. For an already known dispatch ID compare the canonical request first and return the saved state. For a new one, Agent Harness prepares the exact input once. Insert the Conversation entry and pending delivery referencing it in one transaction with unique dispatch ID. A concurrent duplicate loses the insert race and returns the winner's state. A body mismatch is a protocol error. A preparation failure leaves the dispatch unaccepted.
3. Return `accepted` after commit. A single worker claims and durably records its attempt, rechecks stop fences and calls the connector with the saved input. Record `started` on confirmed turn start or `delivered` on confirmed steering. Only a still-eligible start advances the ordinary Task to In Progress, Testing or Fixing. A follower ack never advances it. Persist stop confirmation separately from the original stop request.
4. Losing an ack after commit permits replay of the recorded state. Losing the connector response after a possible effect requires checking evidence for this specific dispatch in that thread. Retry automatically only on connector idempotency or proof the previous attempt can no longer take effect. An expired claim is insufficient. Otherwise save and report `uncertain`, stop resends to the connector and expose the affected Task/instance/dispatch through inspection. Keep enough provider metadata to investigate without copying tool logs into Conversation.
5. Store final text, questions and errors in Conversation first. In that transaction queue the Formation HTTPS update with a stable key derived from the outgoing entry. Submit `POST /tasks/{id}/entries` with actor, active role/start ID, appendage, applicable links and `conversation_ref:{conversation_id,entry_id}`. Formation validates and appends once, then returns its entry ID. Hangar attaches the relationship to the saved outgoing entry. A crash after either commit replays the same update. If the HTTP outcome beats its WSS start report, retain the outcome and replay the confirmed start before applying it. A superseded outcome remains recorded in Conversation and cannot advance a stopped or terminal Task.
6. On a node retirement use `PUT /runtime/nodes/{id}/retirement-fences/{operation_id}` at Formation with `{membership_revision}`. Atomically fence new placement and dispatch, examine outstanding work and return `{state,blockers:[{kind,id,label}]}`. Hold the fence while Hangar commits eligible removal. On rejected removal release it with DELETE on the same route. On committed removal finalize via POST to its `/commit` subresource. Persist intent on both sides and reconcile after a crash, including lost final confirmation. Existing work may continue when the fence is released.

## Requests that precede the first Task

The specs assign project planning to the PM, and only a Drone can hold a Task worker role. The current [audit](../AUDITS/OPEN_SPEC_FINDINGS.md) identifies initiation of the first PM turn and routing of questions back to the Commander as outstanding workflow decisions. The following payloads are **proposals for those paths**.

- Let the receiving Administrator submit `POST /projects/{id}/requests` with `{actor,source_conversation_ref,payload:{comment,attachments}}`. Formation records a project request and returns `{request_id,project_id,manager_id,dispatch_id}`. Push a separate `project_request` frame to the PM with those identifiers and the appendage. It uses the same durable Hangar delivery rules. Its start acknowledgement applies to that request. The PM can then create the first Drone Task using the ordinary Task API.
- Preserve the originating Administrator ID on the project request. For a worker question record the originating Task/entry and relay through that Administrator with the follower/notice mechanism. Carry `question_entry_id` when the Administrator sends the answer through the Task entry API. If two questions are plausible, the Administrator can ask for clarification in its DM. An answer supplies input. Make any decision to resume a Paused worker explicit and bound to its saved role/phase.

## Integration evidence

Test over an actual TLS WebSocket and HTTP listener. Disconnect before acceptance, after acceptance, after connector start, and after a result commits on Formation. Verify one logical entry/effect or a durable uncertain state in each case. Deliver changed contents for an existing ID, race two identical sends, steer in order, reconnect with a partially transmitted registry, stop between claim and start, and hold a replacement through uncertain stop confirmation. Test a later retest/restart on the same agent with a new dispatch ID. Trace a file from one node's Assignee through a Fixer to a Tester on another node by immutable hash. A transition, a transport ack and a coding-tool effect must each be independently observable.
