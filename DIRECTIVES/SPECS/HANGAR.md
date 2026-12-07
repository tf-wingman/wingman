# Hangar service

Hangar runs the Agent Instances hosted on each node. Its harness prepares
input for each agent's coding-tool thread, and its connectors control the turn.
Hangar maintains each agent's Conversation, connects to chat platforms, and
provides cluster-wide Shared Memory.

## Modules

- [Agent Registry](HANGAR_AGENT_REGISTRY.md) — Creates instances from templates and tracks each hosted agent’s identity, group, settings, workspace, and thread binding.
- [Agent Harness](HANGAR_AGENT_HARNESS.md) — Prepares and records turn input and invokes the connector for new turns and mid-turn updates.
- [Coding Agent Connector](HANGAR_AGENT_HARNESS.md#coding-agent-connector) — Provider-specific threads, turns, streaming, interruptions, and outcomes behind a common interface.
- [Conversation](HANGAR_CONVERSATION.md) — Each instance's prompts, follow-up exchanges, results, errors, and links to Task entries. DM history includes file references, reply destinations, and delivery status.
- [Chat Adapter](HANGAR_CHAT_ADAPTER.md) — Platform accounts, DM and shared-chat transport, attachment transfer, and delivery outcomes. Telegram Adapter and Discord Adapter are platform-specific submodules.
- [Shared Memory](HANGAR_SHARED_MEMORY.md) — Shared learnings and the Commander's dictionary.

The [built-in agent catalog](HANGAR_AGENTS.md) lists the templates available to each group.

[Hangar API payloads](HANGAR_API.md)
