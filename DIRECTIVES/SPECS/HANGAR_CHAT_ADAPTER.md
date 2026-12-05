# Chat Adapter

These rules apply to Telegram, Discord, and every future chat platform.
Each platform has its own adapter subpackage. A shared interface carries
message text and attachment references to the harness. The adapter supplies
the sending platform, username, and originating DM. The receiving account
identifies the addressed Agent Instance.

- **Who the Commander can reach.** Wingman has its own Telegram and Discord
  accounts for cluster-wide requests. Each node's Coordinator has its own
  accounts for node-specific requests. These are the two user-facing groups.
- **How Hangar recognizes the user.** Each node's backend TOML file maps
  the Commander's Discord and Telegram handles to the same user entry.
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
- **Message edits.** Hangar uses the message as first received and ignores
  later edits made in the chat app. Send a new message to correct it.
- **Messages with attachments.** Hangar keeps the original message and its
  attachment references pending until every attached file is available in
  File Store. Then it delivers the message and all file references to the
  agent together. A file sent separately arrives as its own message.
- **Direct replies.** The agent replies in the DM where the user sent the
  message, even if the user switches platforms before the reply is ready.
- **Agent-initiated messages.** For a follow-up or feedback relayed from
  another agent, use the DM where the user most recently messaged this
  agent as of send time. Only an incoming user message changes that
  destination.

Switching platforms does not repost earlier messages or files. For example,
the Commander can ask on Discord about a draft previously sent on Telegram.

The initial adapters cover DM text and files. Stored attachments follow the
[immutable storage rules](FILE_STORE_STORAGE.md). Discord voice rooms are outside the DM-only scope.
