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

## Task delivery

1. Each Hangar node keeps a connection to Formation and identifies the agent
   instances it hosts. The node stays available while its agents are idle.
2. Formation's dispatcher follows Task updates and delivers input through the
   hosting node's Hangar API over that connection. It addresses the Agent
   Instance and identifies the Task and source entry alongside the initial
   payload or appendage. Attachment references travel in the payload.
3. Hangar looks up the instance’s bound thread in Agent Registry. Agent Harness prepares
   the input, records it in Conversation, and uses the coding-tool connector to
   start the assigned turn or deliver an update into the active turn.
4. Hangar records the turn result in Conversation and submits it through the
   Formation API on the agent's behalf. Formation appends the update to Task
   history and dispatches any resulting handoff.

See the [Conversation and Task history rules](HANGAR_CONVERSATION.md#conversation-and-task-history),
[Formation dispatch rules](FORMATION_TASK.md), and
[File Storage spec](FILE_STORE_STORAGE.md).
