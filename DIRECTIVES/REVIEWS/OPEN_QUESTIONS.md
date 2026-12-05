# Open design questions

| # | Topic | Remaining question |
| --- | --- | --- |
| 2 | Conversation history | When a Conversation exceeds the model’s input limit, what should the Commander still be able to ask the agent to recall from earlier DMs? |

## Connector verification

Verify thread resumption, interruption, and permission handling against each supported CLI.
For Claude Code, the proposed interface to verify is `claude --print` with `stream-json` input and output.
