# Project

Formation organizes work by project. All assigned project work goes through tasks.
Every project has a name, a workspace directory, and exactly one
[Project Manager](HANGAR_AGENT_REGISTRY.md#agent-groups). Optional resources include a database,
a cache, and build or artifact directories.

Wingman or the Coordinator receiving the Commander's inquiry identifies
the relevant project. The Agent Harness implements project selection.

Wingman and Coordinators can create projects in Formation. The agent that
creates a project assigns its workspace directory and Project Manager.

Formation records one workspace path per project. Every Hangar node must have
its own local project directory at that same path. Wingman does not synchronize
these directories. A file created or edited on one node can therefore be
missing or different at the same path on another node.

Each project has a [Project Library](FORMATION_LIBRARY.md) for its reference documents.

The Commander and administrator agents can submit requests to the designated
Project Manager. Formation records the request before dispatch. Hangar admits
it to the manager's Conversation. Formation links any Tasks the manager
creates for the request using their recorded request ID.
