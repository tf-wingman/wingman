# Conversations and chat adapters

## Conversation

Every instance has a Conversation stored in PostgreSQL, even if it has no
chat account. Formation owns the task history shared among participants.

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
