# Conversations and chat adapters

## Conversation

Every Agent Instance has one **Conversation**, its ordered history stored in
PostgreSQL. This applies to every group, including Drones that never receive a
DM. The Conversation belongs to exactly one instance and its coding-tool
thread. It survives the end of a process and remains on record if the thread is
lost. A new instance starts a new thread and Conversation.

Formation owns the task history that participants share. The harness can
use relevant entries from the agent's Conversation when preparing a turn.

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

If the Commander sends Wingman a draft on Telegram and Wingman identifies
two issues, the Commander can open Discord and ask “How would you fix the
second one?” Wingman answers in Discord using the draft and its earlier reply.
The Telegram exchange stays visible in Telegram. Switching apps does not
repost earlier messages or files. A later reminder also goes to Discord
if that is still where the Commander last messaged Wingman.

### Open communication questions

| Situation | What remains open |
| --- | --- |
| A Coordinator acknowledges a request on Telegram, then the user messages it on Discord. | Does the finished answer still belong to the original request, or is it a follow-up? |
| A reminder is due before the first DM, or the chosen destination is unreachable. | Should the message stay pending? When may delivery retry or use a different destination? |
| A coding session restarts or the message history exceeds the model's input limit. | How much of the recorded DM history must the harness restore to the turn? |
| A platform message is edited, its attachment is deleted, or the download link expires. | What can the agent quote or reopen from that exchange? Attachments already stored in Files follow the [immutable storage rules](FILES.md#file-storage). |

The initial adapters cover DM text and files. Platform-specific attachment
handling and the bot or full-account choice remain open. Discord voice rooms
would require expanding the DM-only scope.
