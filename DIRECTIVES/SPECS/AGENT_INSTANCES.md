# Agent instances and coding tools

## Agent invocation

An agent template is a reusable definition of a role, instructions, and
coding-agent configuration. The harness spawns transient agent instances
from templates. Each instance has its own stable agent ID and display name.
Two agents spawned from the same template have distinct identities.

Agents coordinate their work on Formation tasks. Formation pushes a worker
turn to the harness of the Drone assigned to the active task role.
The harness combines the task input with the agent's instructions and
relevant hive knowledge, then invokes the coding CLI.
A provider process can stop while its agent ID remains on record for
attribution. A fresh instance receives a new ID even if it uses the same
template.

The template format is open. One option is a TOML entry with the template
ID, provider settings, and a path to a Markdown instruction file. Whether
edits apply on the next turn or only in a new conversation is undecided.

### Agent templates

Built-in and Commander-provided templates can describe a specialty such as
accounting or backend engineering. Each instance has one [Agent Group](AGENT_GROUPS.md).
Formation records [Creator, Assignee, Tester, and Fixer](FORMATION_TASK_LIFECYCLE.md#roles-at-creation)
on individual tasks.

## Coding agent control

The common connector contract covers starting or resuming a session, running
a turn, streaming results, interrupting, and closing. The harness supplies
the prompt, task context, and attachment references. Each connector exposes
its supported capabilities, streams provider turn events, and reports process
failures. Codex is the initial connector. Live support for each provider
requires verifying its capabilities against the installed CLI.

An agent can receive a task turn from Formation without a chat account.
When Formation dispatches work after a pause or restart, the agent continues
on the intended task with that task's context, files, and updates. If it cannot resume
that work, Wingman reports the failure on the task. For example, a Fixer
can pause on task A, work on B, and receive an answer on A after a harness
restart. Formation dispatches it with A's context, files, and answer.

Work from other tasks and private DMs stays separate. A coordinator can
share relevant instructions and files by adding them to the task. A failed
attempt to resume a DM preserves the original conversation and its history.

| Connector | Programmatic interface |
| --- | --- |
| Codex | `codex app-server` using JSON-RPC over stdio. |
| OpenCode | `opencode acp` using the Agent Client Protocol over stdio. |
| Claude Code | Proposed `claude --print` with `stream-json` input and output. Verify resume, interrupt, and permission handling with an installed CLI before claiming support. |

https://learn.chatgpt.com/docs/app-server

https://opencode.ai/docs/cli/acp/

https://code.claude.com/docs/en/cli-reference
