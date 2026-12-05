# Shared Memory

Shared Memory makes the Commander's knowledge available across the cluster.
Only messages the Commander sends to Wingman or a Coordinator are eligible
as sources for a memory update. Agent inputs and outputs, including prepared
prompts, Task payloads, and agent replies, are excluded from extraction.
Each entry identifies the source message and where the learning applies.

## What to remember

Keep information that can change how an agent handles future work, such
as standing preferences, project decisions, and the Commander's vocabulary.
Save explicit requests to remember something, definitions, and corrections.
One-off instructions and routine acknowledgements stay in Conversation.

An LLM may propose a memory using the original Commander message. The
proposal identifies the wording that supports it and whether it applies
cluster-wide or to a specific project. Keep a proposal tentative when its
scope is unclear.

## Shared dictionary

The shared dictionary records the Commander's vocabulary, expressions, and
quirks. A meaning the Commander states or confirms is confirmed. A meaning
inferred from their wording stays tentative until the Commander confirms it.
Append corrections with their source and use the corrected entry for future
recall.

DM continuity relies on the original Conversation, independently of extraction.

[Storage and retrieval](DATABASE.md#conversation-and-shared-memory)
