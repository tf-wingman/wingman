# Project Wingman

Project Wingman is a self-hosted agentic factory for work such as coding,
research, legal review, and financial audit. Every agent uses a coding tool.
Examples include Codex, OpenCode, Claude Code, and Antigravity.

Work with agents is append-only. Preserve what an agent received and add
corrections or new instructions as new messages or Task updates.
[Conversation](HANGAR_CONVERSATION.md) · [Task](FORMATION_TASK.md)

## Services

| Service | Responsibility |
| --- | --- |
| [Hangar](HANGAR.md) | Hosts agents on each node and runs their coding-tool threads. |
| [Formation](FORMATION.md) | Manages project work and dispatches it to agents. |
| [File Store](FILE_STORE.md) | Stores immutable files on disk or in S3 and retrieves them by content hash. |

Each service deploys independently. [Codebase](CODEBASE.md)

## Deployment

A Hangar cluster has one Main node and zero or more Secondary nodes. Each
`username@hostname` identifies one node. Each node runs its own agent
runtime. All nodes use one Formation instance and one File Store instance
for the cluster. The deployment configuration file specifies the host node
for each service, which can be Main or a Secondary. All three services can
run together on one node. The current scope assumes a connected cluster.

## User responsibilities

The Commander is the sole user and deploys and manages the cluster. They
manage their chat accounts and keep their handles current in each node's
backend configuration.

## State and configuration

Hangar, Formation, and File Store share one PostgreSQL database with service-owned
schemas. [Database spec](DATABASE.md)

A local installation can run from a source checkout and keep its deployment
configuration in a Git-ignored directory inside that checkout. Track example
configuration. Keep raw credentials and persistent runtime data outside the
checkout.

Agent turns, chat adapters, PostgreSQL Conversation storage, and memory
extraction are specified for future implementation.
