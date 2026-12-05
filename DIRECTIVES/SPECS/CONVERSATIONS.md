# Conversations and chat adapters

## Communication

These rules apply to Telegram, Discord, and every future chat platform.
Each platform has its own adapter subpackage. A shared interface carries
message text and attachment references to the harness. The adapter supplies
the sending platform, username, and originating DM. The receiving account
identifies the coordinator.

- **Who users can reach.** Only agents whose role includes talking to users
  and coordinating other agents can receive direct messages (DMs) from users.
- **How Wingman recognizes the user.** Each node's backend TOML file maps
  the user's Discord and Telegram handles to the same Wingman user entry.
  The handles can differ between platforms. Every node uses the same
  mapping to recognize the user on the sending platform.
- **Whom the user is addressing.** Each exposed agent has its own account on
  each platform where it is available. Each account represents exactly one
  agent. The choice of bot or full account is an adapter implementation detail.
- **Where conversations happen.** The initial scope is one-to-one DMs.
  Group chats and shared channels are outside that scope.
- **What carries across platforms.** A user and an agent have one DM
  conversation across all their platforms. Every DM turn uses the same ordered
  history and working context, including prior user messages, agent replies,
  and references to files they discussed. Switching platforms continues
  that conversation. Conversations with a different user or a different
  agent stay separate.
- **Message order.** The node handling a conversation processes incoming
  messages in the order it receives them across platforms. If the user sends
  the same text twice, both messages are processed in their arrival order.
- **Direct replies.** The agent replies in the DM where the user sent the
  message, even if the user switches platforms before the reply is ready.
- **Agent-initiated messages.** For a follow-up, a scheduled reminder, or
  feedback relayed from another agent, use the DM where the user most
  recently messaged this agent as of send time. Only an incoming user
  message changes that destination.

Think of a manager speaking to the same employee through different DM apps.
If the manager sends a draft on Telegram and the employee identifies two
issues, the manager can open Discord and ask “How would you fix the second
one?” The agent answers in Discord using the draft and its earlier reply.
The Telegram exchange stays visible in Telegram. Switching apps does not
repost earlier messages or files. A later reminder also goes to Discord
if that is still where the manager last messaged the agent.

### Open communication questions

| Situation | What remains open |
| --- | --- |
| A coordinator acknowledges a request on Telegram, then the user messages it on Discord. | Does the finished answer still belong to the original request, or is it a follow-up? |
| A reminder is due before the first DM, or the chosen destination is unreachable. | Should the message stay pending? When may delivery retry or use a different destination? |
| A coding session restarts or runs out of context. | How much of the recorded DM history must the harness restore to the turn? |
| A platform message is edited, its attachment is deleted, or the download link expires. | What can the agent quote or reopen from that exchange? Attachments already stored in Files follow the [immutable storage rules](FILES.md#file-storage). |

The initial adapters cover DM text and files. Platform-specific attachment
handling and the bot or full-account choice remain open. Discord voice rooms
would require expanding the DM-only scope.
