# Conversations and chat adapters

## Conversation

Wingman keeps one ordered Conversation in PostgreSQL for each Agent Instance,
including instances without a chat account. The coding-tool thread executes
the work. A complete mirror of that thread is the upper bound for Conversation
coverage. The current scope covers these inputs and outcomes.

- The exact prompt and attachment references the harness sends to the thread,
  including instructions added to an incoming payload and updates sent during a turn.
- Follow-up questions and answers, and the final output of each completed turn.
- Timeouts, provider safety stops, and other execution errors, including when
  the thread returns no final output.

Detailed tool calls, reasoning logs, and subagent logs stay in the coding tool.

### Conversation and Task history

The hosting Wingman node records each prepared input in Conversation before
sending it to the thread. For task work, it links that input to the Formation
entry that prompted it. The node also records the thread's questions, results,
and errors before sending them to Formation as updates on the same Task.
Each outgoing entry links to its corresponding Task update.

Formation owns the append-only Task history shared across participants.
For example, a Tester's finding appears as output in the Tester's Conversation
and as one finding on the Task. When Formation delivers it to the Fixer, the
Fixer's Conversation records the prompt it receives, linked to that same finding.

## Communication

These rules apply to Telegram, Discord, and every future chat platform.
Each platform has its own adapter subpackage. A shared interface carries
message text and attachment references to the harness. The adapter supplies
the sending platform, username, and originating DM. The receiving account
identifies the addressed Agent Instance.

- **Who the Commander can reach.** Wingman has its own Telegram and Discord
  accounts for cluster-wide requests. Each node's Coordinator has its own
  accounts for node-specific requests. These are the two user-facing groups.
- **How Wingman recognizes the user.** Each node's backend TOML file maps
  the user's Discord and Telegram handles to the same Wingman user entry.
  The handles can differ between platforms. Every node uses the same
  mapping to recognize the user on the sending platform.
- **Whom the user is addressing.** Each exposed agent has its own account on
  each platform where it is available. Each account represents exactly one
  agent. The choice of bot or full account is an adapter implementation detail.
- **Where conversations happen.** The initial scope is one-to-one DMs.
  Group chats and shared channels are outside that scope.
- **What carries across platforms.** The Commander continues the same
  Conversation with an agent across all its DMs. Each turn draws on the
  same ordered history of messages, replies, and file references, regardless
  of platform. Addressing a different agent opens that agent's own exchange.
- **Message order.** The node handling a conversation processes incoming
  messages in the order it receives them across platforms. If the user sends
  the same text twice, both messages are processed in their arrival order.
- **Direct replies.** The agent replies in the DM where the user sent the
  message, even if the user switches platforms before the reply is ready.
- **Agent-initiated messages.** For a follow-up, a scheduled reminder, or
  feedback relayed from another agent, use the DM where the user most
  recently messaged this agent as of send time. Only an incoming user
  message changes that destination.

Switching platforms does not repost earlier messages or files. For example,
the Commander can ask on Discord about a draft previously sent on Telegram.

The initial adapters cover DM text and files. Stored attachments follow the
[immutable storage rules](FILES.md#file-storage). Discord voice rooms are outside the DM-only scope.
