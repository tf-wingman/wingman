# Formation projects and scheduling

Formation organizes work by project. All assigned project work goes through tasks.
Every project has a name, a workspace directory, and exactly one
[Project Manager](WINGMAN_AGENTS.md#agent-groups). Optional resources include a database,
a cache, and build or artifact directories.

Wingman or the Coordinator receiving the Commander's inquiry identifies
the relevant project. The agent harness implements project selection.

User-facing agents send scheduled reminders according to the
[DM routing rules](WINGMAN_CHAT.md).

## Document libraries

Each project has a **Project Library** for its reference documents. The
Commander and agents choose what to document and in how much detail. A
library can hold just the project goals, detailed architecture and test
cases, or pointers to material in the project repository or workspace.

Formation has one **Shared Library** for documents useful across projects,
such as database design patterns or audit procedures.

Each library has an `INDEX.md` listing its documents. An agent working on a
project can consult both indexes and choose which documents to include in its turn.
