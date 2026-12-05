# Codebase

Project Wingman is a monorepo for three independently deployable services.
Each service owns its data and can scale independently. A single-node
installation can run all three on one machine.

| Service | Owns | Initial deployment |
| --- | --- | --- |
| Wingman | Agent instances and templates, the harness, coding-tool threads and connectors, chat adapters, Conversations, and Hive Memory. | One runtime on each Wingman node. The Main node and any Secondary nodes run the same service. |
| Formation | Projects, Project Libraries, the Shared Library, append-only Tasks, scheduling, and dispatch. | One standalone instance shared by all Wingman nodes. Its dispatcher runs as a background worker inside Formation. |
| Files | Storage and retrieval of immutable files by content hash. | One shared service backed by disk or S3. Wingman and Formation use its file references. |

Wingman nodes share a Wingman database for per-instance Conversations and
cluster-wide Hive Memory. Formation owns its own database for project and Task
records. The databases can share a database server.

## Task delivery

1. Each Wingman node keeps a connection to Formation and identifies the agent
   instances it hosts. The node stays available while its agents are idle.
2. Formation's dispatcher follows Task updates, identifies the recipient, and
   pushes the initial payload or appendage with its file references to that
   instance's node. The node delivers it through the harness to the coding-tool
   thread, starting a turn or updating one already in progress.
3. Wingman records the agent's response in its Conversation and sends the Task
   update to Formation. Formation records it and dispatches any resulting handoff.

See the [Conversation and Task history rules](CONVERSATIONS.md#conversation-and-task-history),
[Formation dispatch rules](FORMATION.md#formation-task-history), and
[Files storage contract](FILES.md#file-storage).
