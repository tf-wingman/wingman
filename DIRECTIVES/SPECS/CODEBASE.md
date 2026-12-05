# Codebase

Project Wingman is a monorepo for three independently deployable services.
Each service owns its data and can scale independently. A single-node
installation can run all three on one machine.

| Service | Owns | Initial deployment |
| --- | --- | --- |
| Wingman | Agent instances and templates, the harness, coding-tool threads and connectors, chat adapters, Conversations, and Hive Memory. | One runtime on each Wingman node. The Main node and any Secondary nodes run the same service. |
| Formation | Projects, Project Libraries, the Shared Library, append-only Tasks, scheduling, and dispatch. | One standalone instance shared by all Wingman nodes. Its dispatcher runs as a background worker inside Formation. |
| Files | Storage and retrieval of immutable files by content hash. | One shared service backed by disk or S3. Wingman and Formation use its file references. |

All three services share one PostgreSQL database. Each service owns one or more
schemas, named for the service or a domain within it. [Database spec](DATABASE.md)

## Task delivery

1. Each Wingman node keeps a connection to Formation and identifies the agent
   instances it hosts. The node stays available while its agents are idle.
2. Formation's dispatcher follows Task updates and delivers input through the
   hosting node's Wingman API over that connection. It addresses the Agent
   Instance and identifies the Task and source entry alongside the initial
   payload or appendage. Attachment references travel in the payload.
3. The node resolves the instance to its coding-tool thread. Its harness prepares
   the input, records it in Conversation, and uses the coding-tool connector to
   start the assigned turn or deliver an update into the active turn.
4. Wingman records the turn result in Conversation and submits it through the
   Formation API on the agent's behalf. Formation appends the update to Task
   history and dispatches any resulting handoff.

See the [Conversation and Task history rules](CONVERSATIONS.md#conversation-and-task-history),
[Formation dispatch rules](FORMATION.md#formation-task-history), and
[Files storage contract](FILES.md#file-storage).
