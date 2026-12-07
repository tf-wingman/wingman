# Glossary

## Product and cluster

- **Project Wingman** — The self-hosted product the Commander uses to run a fleet of agents for coding, research, audits, and other work.
- **Hangar** — The service that hosts agent instances on each node and runs their coding-tool threads.
- **Commander** — The sole human user who deploys, manages, and uses a Hangar cluster.
- **Hangar cluster** — One Commander's deployment of a Main node and any Secondary nodes, sharing Formation and File Store.
- **Hangar node / Node** — A member of the cluster identified by `username@hostname`, with its own agent runtime and Coordinator.
- **Main node** — The cluster's designated primary node, where the Wingman agent usually runs.
- **Secondary node** — Any additional node in the cluster. It runs its own agents and uses the same shared services as Main.
- **Module** — A component within a service that owns a distinct responsibility, such as Hangar's Agent Harness.

## Agents and groups

- **Agent Instance** — An individual agent hosted by Hangar and created from a template, with its own stable ID, coding-tool thread, and Conversation.
- **Agent Template** — Reusable instructions, default model, and default reasoning effort used to create agent instances.
- **Agent Group** — The cluster responsibility assigned to an agent instance. Each instance belongs to exactly one group.
- **Wingman** — Agent group with one member who administers the Hangar cluster and serves as the Commander's usual contact.
- **Coordinator** — Agent group with one member per node who administers that node and handles the Commander's node-specific requests.
- **Project Manager** — Agent group with one member per Formation project who tracks its tasks, documents, notes, and status.
- **Drone** — Agent group whose members carry out assigned project work. Each instance can serve as Assignee, Tester, or Fixer on at most one Formation Task in its lifetime.

## Agent runtime and shared records

- **Agent Registry** — The Hangar module that creates instances from templates and tracks the agents hosted on a node, their settings, workspaces, and thread bindings.
- **Agent Harness** — The Hangar module that prepares turn input, records it in Conversation, and invokes the connector for the addressed agent.
- **Coding Agent Connector** — The Hangar module that controls coding agents through a common interface for threads, turns, results, and interruptions.
- **Coding-tool thread** — The thread one agent instance uses in its coding tool for its lifetime. The process can restart on that same thread.
- **Chat Adapter** — The Hangar module that sends and receives DM and shared-chat text and files and reports delivery outcomes through platform-specific adapters.
- **Conversation** — Hangar's ordered record of the inputs sent to one agent instance's coding-tool thread and the questions, turn results, and errors it returns. For a chat-facing agent, it also preserves the exchange across its DMs.
- **Shared Memory** — The Hangar module that shares knowledge drawn from the Commander's messages to Wingman and Coordinators. Each entry identifies its source message and where it applies.
- **Shared dictionary** — The part of Shared Memory that records the Commander's vocabulary and expressions, distinguishing stated meanings from tentative interpretations.
- **File Store** — The service that stores immutable files and retrieves them by content hash. Identical bytes share one stored file.
- **Attachment** — A reference to a stored file that carries its content hash and the filename used when it was attached.

## Projects and tasks

- **Formation** — The service that records projects and tasks, schedules task work, and pushes updates and handoffs to the assigned agents.
- **Project** — A named unit of work in Formation with one Project Manager and a workspace path common to all nodes. Each node has its own local directory at that path.
- **Library** — The Formation module that manages document membership and the index for each Project Library and the Shared Library.
- **Project Library** — An indexed collection of reference documents for one Formation project.
- **Shared Library** — Formation's indexed collection of reference documents available to agents across all its projects.
- **Task** — A unit of assigned project work in Formation. Its payload, updates, and outcomes form one append-only history.
- **Task Role** — An immutable record identifying a Task’s Creator or a Drone assigned to work as Assignee, Tester, or Fixer.
- **Creator** — The required task role held by the agent that creates the task.
- **Assignee** — The required task role held by the Drone that performs the initial work and decides the outcome when there is no Tester.
- **Tester** — The task role that checks a submission and either marks the task Done or sends findings to the Fixer.
- **Fixer** — The task role that addresses the Tester's findings and submits corrections for retesting, or declares the task unachievable. Tester and Fixer are assigned together.
- **Task payload** — The title, description, and attachments Formation sends to the Assignee for the initial work.
- **Appendage payload** — The comment text and attachments appended to a task for an update or handoff.
- **Handoff** — The point when one task role submits output, findings, or a fix for the next role to act on.
