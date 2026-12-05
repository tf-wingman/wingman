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
