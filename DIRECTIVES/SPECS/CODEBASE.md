# Codebase

Project Wingman is a monorepo for three independently deployable services.
Each service owns its data and can scale independently. A single-node
installation can run all three on one machine.

Each service specification lists the modules that structure its implementation.

| Service | Initial deployment |
| --- | --- |
| [Hangar](HANGAR.md) | One runtime on each Hangar node. The Main node and any Secondary nodes run the same service. |
| [Formation](FORMATION.md) | One standalone instance shared by all Hangar nodes. Its dispatcher runs as a background worker inside Formation. |
| [File Store](FILE_STORE.md) | One shared service backed by disk or S3. Hangar and Formation use its file references. |

All three services share one PostgreSQL database. Each service owns one or more
schemas, named for the service or a domain within it. [Database spec](DATABASE.md)

## Service connections

Use HTTPS for service API calls. A Hangar node uses another node's Hangar API
for runtime administration, such as listing or starting agents on that node.
Use SSH for host administration, such as installing software or inspecting
host logs.

Task traffic goes through Formation. Each Hangar node initiates one
persistent secure WebSocket to Formation. The WebSocket can share
Formation's HTTPS listener, typically on TCP port 443.

## Task delivery

1. Each Hangar node registers the agent instances it hosts with Formation
   over its WebSocket and keeps the connection open while its agents are idle.
2. Formation pushes Task payloads, updates, and stop requests to the
   hosting node over that connection. A payload identifies the Agent
   Instance, Task, and source entry. Attachment references travel in the
   payload, and Hangar retrieves files by hash through the File Store HTTPS API.
3. Hangar looks up the instance's bound thread in Agent Registry. Agent
   Harness prepares the input, records it in Conversation, and uses the
   coding-tool connector to start or update a turn. The connector also
   handles stop requests.
4. Hangar records the turn result in Conversation and submits it through the
   Formation HTTPS API on the agent's behalf. Formation appends the update
   to Task history and dispatches any resulting handoff.

See the [Conversation and Task history rules](HANGAR_CONVERSATION.md#conversation-and-task-history),
[Formation dispatch rules](FORMATION_TASK.md), and
[File Storage spec](FILE_STORE_STORAGE.md).

### Dispatch retries

Formation persists a unique dispatch ID before sending each turn start or
mid-turn update. It reuses that ID and the same request on every resend,
including after a restart. A new retest or resumed execution gets a new ID.
A mid-turn update identifies the start dispatch of its intended turn.

Hangar acknowledges **accepted** only after one PostgreSQL transaction commits
both the exact prepared input in Conversation and a pending delivery referencing
that entry. A repeated ID with the same request returns the latest recorded
delivery state, including when two copies arrive together. Reusing an ID with
a different request is an error.

After commit, one Hangar worker claims the delivery and sends the saved input.
Hangar durably records the attempt before calling the connector. On confirmation
it records **started** for a turn or **delivered** for a mid-turn update, then
reports that state to Formation. An acknowledgement lost in transit can be
reported again from the delivery record.

If Hangar loses confirmation after a possible send, it checks the bound thread
for evidence of that specific dispatch. A confirmed effect completes delivery.
A retry is safe only if the connector guarantees idempotency for the same ID
or Hangar establishes that the earlier attempt cannot take effect. An expired
worker claim alone cannot establish that. Otherwise Hangar records **uncertain**,
reports it to Formation for the Commander to see, and holds automatic retries.
Formation keeps the same dispatch ID while its outcome is unresolved.
All sends and retries remain subject to the Task’s stop and cancellation rules.
