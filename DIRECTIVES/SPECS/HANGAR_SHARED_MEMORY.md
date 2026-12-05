# Shared Memory

Shared Memory makes the Commander's knowledge available across the cluster.
Only messages the Commander sends to Wingman or a Coordinator are eligible
as sources for a memory update. Agent inputs and outputs, including prepared
prompts, Task payloads, and agent replies, are excluded from extraction.
Each entry identifies the source message and where the learning applies.

The shared dictionary records the Commander's vocabulary, expressions, and
quirks. Entries distinguish stated meanings from tentative interpretations.
DM continuity relies on the original Conversation, independently of extraction.
