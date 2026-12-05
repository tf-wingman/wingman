# Wingman service

Wingman runs the Agent Instances hosted on each node. Its harness prepares
input for each agent's coding-tool thread, and its connectors control the turn.
Wingman owns Conversations, chat adapters, and cluster-wide Hive Memory.

## Specifications

- [Agents](WINGMAN_AGENTS.md) — Groups, templates, instance identity, and coding-tool execution.
- [Conversations](WINGMAN_CONVERSATIONS.md) — Each instance's history and its links to Formation Task entries.
- [Chat adapters](WINGMAN_CHAT.md) — Telegram and Discord accounts, DM routing, and attachments.
- [Hive Memory](WINGMAN_HIVE_MEMORY.md) — Shared learnings and the Commander's dictionary.
- [Wingman API payloads](WINGMAN_API.md)
