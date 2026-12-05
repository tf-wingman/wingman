# Hangar service

Hangar runs the Agent Instances hosted on each node. Its harness prepares
input for each agent's coding-tool thread, and its connectors control the turn.
Hangar owns Conversations, chat adapters, and cluster-wide Shared Memory.

## Modules

- [Agent harness](HANGAR_AGENTS.md) — Agent groups, templates, instance identity, workspaces, prompt assembly, and connector invocation.
- [Coding-agent connectors](HANGAR_AGENTS.md#coding-agent-control) — Provider-specific threads, turns, streaming, interruptions, and outcomes behind a common interface.
- [Conversations](HANGAR_CONVERSATIONS.md) — Each instance's prompts, follow-up exchanges, results, errors, and links to Task entries. DM history includes file references, reply destinations, and delivery status.
- [Communication adapters](HANGAR_CHAT.md) — Platform accounts, DM transport, attachment transfer, and delivery outcomes. Telegram and Discord each have a submodule.
- [Shared Memory](HANGAR_SHARED_MEMORY.md) — Shared learnings and the Commander's dictionary.

[Hangar API payloads](HANGAR_API.md)
