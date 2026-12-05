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
runtime and uses the cluster's shared Formation and File Store services. All
three can run together on one node. The current scope assumes a connected cluster.

## User responsibilities

The Commander is the sole user and deploys and manages the cluster. They
manage their chat accounts and keep their handles current in each node's
backend configuration.

## State and configuration

Hangar, Formation, and File Store share one PostgreSQL database with service-owned
schemas. [Database spec](DATABASE.md)

The current backend is one installable Python component under `backend/`.
Its FastAPI process takes an explicit TOML configuration and exposes
`GET /health`. Deployment configuration and raw credentials live outside
the repository.

Agent turns, chat adapters, PostgreSQL Conversation storage, and memory
extraction are specified for future implementation.
