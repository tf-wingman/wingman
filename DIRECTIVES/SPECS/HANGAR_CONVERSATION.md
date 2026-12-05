# Conversation

Hangar keeps one ordered, append-only Conversation in PostgreSQL for each Agent
Instance, including instances without a chat account. The coding-tool thread executes
the work. A complete mirror of that thread is the upper bound for Conversation
coverage. The current scope covers these inputs and outcomes.

- The exact prompt and attachment references the harness sends to the thread,
  including instructions added to an incoming payload and updates sent during a turn.
- Follow-up questions and answers, and the final output of each completed turn.
- Timeouts, provider safety stops, and other execution errors, including when
  the thread returns no final output.

Detailed tool calls, reasoning logs, and subagent logs stay in the coding tool.

## Conversation and Task history

The hosting Hangar node records each prepared input in Conversation before
sending it to the thread. For task work, it links that input to the Formation
entry that prompted it. The node also records the thread's questions, results,
and errors before sending them to Formation as updates on the same Task.
Each outgoing entry links to its corresponding Task update.

Formation owns the append-only Task history shared across participants.
For example, a Tester's finding appears as output in the Tester's Conversation
and as one finding on the Task. When Formation delivers it to the Fixer, the
Fixer's Conversation records the prompt it receives, linked to that same finding.
