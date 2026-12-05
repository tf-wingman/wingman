# Project Wingman

Project Wingman is a self-hosted agentic factory for work such as coding,
research, legal review, and financial audit. Every agent uses a coding tool.
Examples include Codex, OpenCode, Claude Code, and Antigravity. The three
independently deployable services are [Hangar, Formation, and Files](CODEBASE.md).

## Deployment

A Hangar cluster has one Main node and zero or more Secondary nodes. Each
`username@hostname` identifies one node. Each node runs its own agent
runtime and uses the cluster's shared Formation and Files services. All
three can run together on one node. The current scope assumes a connected cluster.

## User responsibilities

The Commander is the sole user and deploys and manages the cluster. They
manage their chat accounts and keep their handles current in each node's
backend configuration.

## Architectural pillars

Project Wingman has seven pillars. Each pillar is a decoupled module with a distinct responsibility.

| Pillar | Owns |
| --- | --- |
| Communication adapters | Platform accounts, DM transport, attachments, and delivery outcomes. |
| Conversations | Each instance's prompts, follow-up exchanges, turn results, and errors, plus DM history, file references, reply destinations, and delivery status. |
| Agent harness | Templates, instance identities, workspaces, prompt assembly, and connector invocation. |
| Coding-agent connectors | Provider-specific sessions, turns, streaming, interruptions, and process outcomes behind a common interface. |
| Hive Memory | Shared learnings, their evidence and applicability, and the Commander's dictionary. |
| Formation | Project records, Project Libraries, the Shared Library, append-only tasks, scheduling, and the queue for task updates and handoffs. |
| Files | Storage and retrieval of immutable files by content hash on disk or in S3. |

## State and configuration

Hangar, Formation, and Files share one PostgreSQL database with service-owned
schemas. [Database spec](DATABASE.md)

The current backend is one installable Python component under `backend/`.
Its FastAPI process takes an explicit TOML configuration and exposes
`GET /health`. Deployment configuration and raw credentials live outside
the repository.

Agent turns, chat adapters, PostgreSQL Conversation storage, and memory
extraction are specified for future implementation.
