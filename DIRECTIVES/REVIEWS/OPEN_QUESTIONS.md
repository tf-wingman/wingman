# Open design questions

| # | Topic | Remaining question |
| --- | --- | --- |
| 1 | Reminder destination | If the Commander has never messaged this agent, should its reminder wait for the first DM? If the last-used DM is unreachable, should Hangar retry there or may it use another platform? |
| 2 | Conversation history | When a Conversation exceeds the model’s input limit, what should the Commander still be able to ask the agent to recall from earlier DMs? |
| 3 | Edited DM | If the Commander edits a message after the agent has received it, what should the agent see on its next turn? |
| 4 | Missing attachment | If a platform deletes an attachment or its link expires before File Store receives the bytes, what should the agent and Commander see? |
| 5 | Project creation | When Wingman or a Coordinator receives a request that fits no existing Project, which agent creates the new Project in Formation? |
| 6 | Reminder after restart | If Formation or Hangar restarts after a reminder becomes due but before delivery is confirmed, should the Commander still receive it? What if the platform already delivered it? |
| 7 | Cancellation cutoff | How long can a Task remain Stopped by User before Formation cancels it automatically? |
| 8 | Shared Memory | What triggers extraction of a learning from a Conversation? How is a tentative dictionary meaning confirmed or corrected? |

## Connector verification

Verify thread resumption, interruption, and permission handling against each supported CLI.
For Claude Code, the proposed interface to verify is `claude --print` with `stream-json` input and output.
