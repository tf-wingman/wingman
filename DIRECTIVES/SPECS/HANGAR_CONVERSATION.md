# Conversation

Hangar keeps one ordered, append-only Conversation in PostgreSQL for each Agent
Instance, including instances without a chat account. The coding-tool thread executes
the work. A complete mirror of that thread is the upper bound for Conversation
coverage. The current scope covers these inputs and outcomes.

- The exact prompt and attachment references the harness prepares for delivery,
  including instructions added to an incoming payload and mid-turn updates.
- Follow-up questions and answers, and the final output of each completed turn.
- Timeouts, provider safety stops, and other execution errors, including when
  the thread returns no final output.

Hangar retains bounded, user-visible evidence of file changes and commands for
observed turns. Conversation exposes the summary on the outcome entry. The
underlying tool retains the raw payloads, reasoning and subagent logs.

## Conversation and Task history

The hosting Hangar node records each prepared input in Conversation before
sending it to the thread. For Task work, one Conversation input is linked to
the source Formation entry and dispatch ID. It remains available even if
the connector never receives it. The linked delivery record supplies the
[delivery state](CODEBASE.md#dispatch-retries) without changing the original input.
The node also records the thread's questions, results,
and errors before sending them to Formation as updates on the same Task.
Each outgoing entry links to its corresponding Task update.

Formation owns the append-only Task history shared across participants.
For example, a Tester's finding appears as output in the Tester's Conversation
and as one finding on the Task. When Formation delivers it to the Fixer, the
Fixer's Conversation records the prompt it receives, linked to that same finding.
