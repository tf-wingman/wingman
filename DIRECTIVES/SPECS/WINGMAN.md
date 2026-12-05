# Wingman

Wingman is a self-hosted agent factory that can run on one PC or pool
several nodes. The Wingman monorepo in `main/` owns the agent runtime,
Tasks (Formation), and Files. The backend uses Python, FastAPI, and SQLite.
Deployment determines which components run on each node.

## Deployment

On one PC, the runtime, Formation, and Files can run together. The current
scope assumes the whole cluster stays intact and its nodes remain connected
to each other. Each agent node runs its own runtime and uses the cluster's
shared Formation service and Files storage.

The initial backend runs in one process with SQLite. Formation's internal
queue technology is an implementation choice. Redis is an option if a
measured workload needs cross-process event delivery.

## User responsibilities

1. **Cluster ownership.** Each Wingman cluster has one human user, who
   deploys, manages, and uses it themselves.
2. **Account management.** The user is responsible for managing their own
   accounts on the chat platforms they connect to Wingman and keeping the
   corresponding handles current in every node's backend configuration.

## Module boundaries

| Module | Owns |
| --- | --- |
| Communication adapters | Platform accounts and DM transport. Each adapter receives messages and uploads, delivers replies and files to the selected DM, and reports delivery outcomes. |
| Conversations | The authoritative exchange for each user–agent pair, including ordered messages, file references, reply destinations, and delivery status. Supplies conversation context to authorized callers. |
| Agent harness | Agent templates, spawned instance identities, workspaces, and context assembly for each turn. Invokes the configured coding-agent connector. |
| Coding-agent connectors | CLI sessions, turns, streaming, interruptions, and process outcomes. Each provider has its own adapter behind a common interface. |
| Hive Memory | Shared knowledge that agents contribute and recall across the cluster, with evidence and context for each learning. Includes a user dictionary for vocabulary, expressions, and tentative interpretations. |
| Tasks (Formation) | Project data, task history, scheduling, and the message queue through which agents coordinate work. Routes task updates and handoffs to their consumers. |
| Files | Simple storage and retrieval of immutable files on disk or in S3. A content hash identifies each stored file. |

For example, a coordinator can create or update a Formation task with the
user's request and a file received on Telegram. A worker on another node receives
the request through the task, retrieves the file by reference, and posts
its result to the task. The coordinator can then relay the result to the
user. Conversations retains the private DM exchange. The coordinator
chooses which instructions and file references to include on the task.

## State and configuration

The backend is one installable Python component under `backend/`, with a
FastAPI entry point. The service takes an explicit TOML file. Deployment
configuration and raw credentials live outside the repository. The backend
verifies its configured SQLite database at startup and exposes `GET /health`.

The first backend foundation provides service configuration and health.
Agent turns, chat adapters, and memory extraction are specified for future
implementation.
