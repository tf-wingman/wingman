# Open design questions

## Communication

| Situation | What remains open |
| --- | --- |
| A Coordinator acknowledges a request on Telegram, then the user messages it on Discord. | Does the finished answer still belong to the original request, or is it a follow-up? |
| A reminder is due before the first DM, or the chosen destination is unreachable. | Should the message stay pending? When may delivery retry or use a different destination? |
| A coding session restarts or the message history exceeds the model's input limit. | How much of the recorded DM history must the harness restore to the turn? |
| A platform message is edited, its attachment is deleted, or the download link expires. | What can the agent quote or reopen from that exchange? |

Platform-specific attachment handling and the choice of bot or full account remain open for each adapter.

## Formation

| Topic | Open question |
| --- | --- |
| Projects | Which agents can create a project? Who else can follow its work? |
| Dependencies | What makes a dependent task eligible? What happens if a prerequisite fails or two tasks depend on each other? |
| Reminders | Who records when a reminder is due or delivered? What happens if Wingman restarts between those events? |
| Cancellation | How long does a user stop last before automatic cancellation? |
| Queue | Which queue technology should Formation use? Redis is an option if a measured workload needs cross-process delivery. |

## Agent templates and connectors

The template file format remains open. Verify each planned connector interface against its installed CLI.
For Claude Code, the proposed interface is `claude --print` with `stream-json` input and output.
Resume, interrupt, and permission handling still need verification.

https://code.claude.com/docs/en/cli-reference

## Hive Memory

How do observations enter Hive Memory? How are tentative dictionary entries confirmed or corrected?
