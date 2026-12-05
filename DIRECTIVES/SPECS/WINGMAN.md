# Wingman

Project Wingman is a self-hosted agentic factory. Its agents can work
together on software development, research, legal review, financial audit,
or other work the Commander delegates. Each Wingman agent runs on a coding
tool and uses a built-in or Commander-provided template. The monorepo owns
the agent runtime, Tasks (Formation), and Files.

## Deployment

A cluster has one or more nodes. Exactly one is the **Main** node. Every
other node is a **Secondary** node. A node is identified by `username@hostname`,
with one Wingman deployment for that operating-system user on that host. Two
usernames on the same host can identify two nodes in the same Commander's cluster.

Each node runs its own agent runtime. All nodes use the cluster's shared
Formation service and Files storage. On a single node these components
can run together. The current scope assumes the cluster stays intact and
its nodes remain connected.

The current backend foundation runs in one process and checks SQLite at
startup. The specified store for each Agent Instance's Conversation is
PostgreSQL. Formation's internal queue technology is an implementation
choice. Redis is an option if a measured workload needs cross-process
event delivery.

## User responsibilities

1. **Cluster ownership.** The Commander is the single human user who
   deploys, manages, and uses the cluster.
2. **Account management.** The user is responsible for managing their own
   accounts on the chat platforms they connect to Wingman and keeping the
   corresponding handles current in every node's backend configuration.

## Module boundaries

| Module | Owns |
| --- | --- |
| Communication adapters | Platform accounts and DM transport. Each adapter receives messages and uploads, delivers replies and files to the selected DM, and reports delivery outcomes. |
| Conversations | Each agent's ordered history. For agents with chat accounts, this includes DM exchanges, file references, reply destinations, and delivery status. |
| Agent harness | Agent templates, spawned instance identities, and workspaces. Prepares each turn's prompt and invokes the configured coding-agent connector. |
| Coding-agent connectors | CLI sessions, turns, streaming, interruptions, and process outcomes. Each provider has its own adapter behind a common interface. |
| Hive Memory | Shared knowledge that agents contribute and recall across the cluster, including the evidence for each learning and when it applies. Includes a user dictionary for vocabulary, expressions, and tentative interpretations. |
| Tasks (Formation) | Project data, task history, scheduling, and the message queue through which agents coordinate work. Routes task updates and handoffs to their consumers. |
| Files | Simple storage and retrieval of immutable files on disk or in S3. A content hash identifies each stored file. |

For example, the Commander sends Wingman a contract on Telegram. Wingman
identifies the project and works with its Project Manager to request a
review through Formation. A Drone on another node receives the task,
retrieves the contract by reference, and posts its result on the task.
Wingman can relay the result to the Commander. The task carries the
instructions and files selected for the review. Conversations keeps the DM exchange.

## State and configuration

The backend is one installable Python component under `backend/`, with a
FastAPI entry point. The service takes an explicit TOML file. Deployment
configuration and raw credentials live outside the repository. The backend
exposes `GET /health`.

The first backend foundation provides service configuration and health.
Agent turns, PostgreSQL Conversation storage, chat adapters, and memory
extraction are specified for future implementation.
