# Agent groups

Every Agent Instance belongs to exactly one Agent Group. The group defines
its responsibility in the cluster. Its template describes how it does its
work. Formation records which instance fills each role on a particular task.

| Agent Group | Assignment | Responsibility |
| --- | --- | --- |
| Wingman | Exactly one per cluster, normally on the Main node. | Administers the entire cluster. Has its own chat accounts and is the Commander's usual point of contact. |
| Coordinator | Exactly one per node, including the Main node. | Administers its own node. The Commander can contact it directly to debug, manage, or work on that node. |
| Project Manager | Exactly one per Formation project. Can run on any node. | Keeps track of the project's tasks, documents, notes, and status. Wingman and Coordinators work with that project's manager on tasks and status. |
| Specialist | As needed for a project's work. | Helps the Project Manager research questions, maintain documents, clarify scope and specifications, and prepare tasks. Its template supplies the relevant expertise. |
| Drone | As needed for task execution. | Performs the work assigned through Formation. Assignee, Tester, and Fixer each require a Drone instance. |

Even a single-node cluster has a Wingman and a separate Coordinator on
that node. They have distinct chat accounts and Conversations.

## Coordination and access

Any two agents in the same cluster can exchange messages in both directions.
Agents coordinate project work through Formation. For example, a Specialist
can post a clarification to a task while a Drone holds its Assignee role.

Groups, instructions, and workflows guide which responsibilities an agent
exercises. Wingman currently assumes a trusted cluster with no agent
authentication, authorization, or permission system. The Coordinator's
administrative remit is its own node. The Wingman agent's remit covers all nodes.
