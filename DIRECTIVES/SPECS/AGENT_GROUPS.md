# Agent groups

Each Agent Instance belongs to exactly one group.

| Group | Assignment | Responsibility |
| --- | --- | --- |
| Wingman | One per cluster, usually on Main | Has full cluster access. The Commander's usual contact. |
| Coordinator | One per node, including Main | Administers that node and handles node-specific requests from the Commander. |
| Project Manager | One per Formation project, on any node | Tracks the project's tasks, documents, notes, and status. Wingman and Coordinators work with this agent on project tasks and status. |
| Specialist | As needed | Helps the Project Manager research topics, maintain documents and specifications, clarify scope, and prepare tasks. |
| Drone | As needed | Carries out task work. Only Drones can fill the Assignee, Tester, or Fixer fields. |

Wingman and the Main node's Coordinator are separate agents. Any two agents
in the cluster can communicate. Groups, instructions, and workflows guide
access. Agent authentication and permission enforcement are outside current scope.
