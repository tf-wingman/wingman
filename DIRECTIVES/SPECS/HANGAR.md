# Hangar service

Hangar runs the Agent Instances hosted on each node. Its harness prepares
input for each agent's coding-tool thread, and its connectors control the turn.
Hangar owns Conversations, chat adapters, and cluster-wide Hive Memory.

## Specifications

- [Agents](HANGAR_AGENTS.md) — Groups, templates, instance identity, and coding-tool execution.
- [Conversations](HANGAR_CONVERSATIONS.md) — Each instance's history and its links to Formation Task entries.
- [Chat adapters](HANGAR_CHAT.md) — Telegram and Discord accounts, DM routing, and attachments.
- [Hive Memory](HANGAR_HIVE_MEMORY.md) — Shared learnings and the Commander's dictionary.
- [Hangar API payloads](HANGAR_API.md)
