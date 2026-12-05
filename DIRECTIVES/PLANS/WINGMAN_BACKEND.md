# Wingman backend plan

## Goal

Plan the Wingman backend in one monorepo under `main/`. Its seven pillars
cover the node-local agent runtime, shared knowledge, project coordination
through Tasks (Formation), and durable file storage and retrieval. The
[module boundaries](../SPECS/WINGMAN.md#module-boundaries) define ownership.

An invocation carries a prompt, context, and attachment references. Wingman
executes the invocation and exposes provider turn events.

## First cut

1. **Foundation implemented.** The repo has a single installable Python
   component under `backend/`, a FastAPI entry point, explicit local TOML
   configuration, and SQLite startup verification.
2. Define the provider-neutral turn and attachment boundaries. Implement
   Codex first and validate start, stream, cancel, resume, and process failure.
   Add OpenCode and Claude Code independently against the same contract.
3. Define how the harness spawns an agent from a template and records its
   instance identity. Support task continuity across pauses and restarts,
   and preserve each user's DM history with their coordinator. Define
   contribution and recall against Hive Memory.
4. Use the agreed Telegram and Discord DM rules to build the text and file
   adapters. Keep each platform in its own subpackage and share the interface
   that passes messages and attachment references to the harness.
5. Implement [immutable file storage](../SPECS/WINGMAN.md#file-storage)
   for chats and tasks. Check the checksum before upload, reuse an existing
   file on a match, and retain the original filename on each attachment.
6. Pass the [initial task payload](../SPECS/WINGMAN.md#formation-task-history)
   from Formation to the assignee's harness for prompt assembly. Append
   comments to the task and supply them to the active worker's context.
   Implement the [Formation task lifecycle](../SPECS/FORMATION_TASK_LIFECYCLE.md).
   Validate role assignments at creation, offer the suggested presets, and
   dispatch each turn to the agent holding its role. Append each handoff
   and verdict to the task. Have Formation listen for task changes and push
   initial and appendage payloads to the appropriate agent's harness.
   Track the active phase for resumption and enforce stops
   before dispatching the next turn. Choose the cancellation cutoff and
   how to notify Formation when it expires. The internal queue technology
   remains an implementation choice.

## Deployment

On one PC, the runtime, Formation, and Files can run together. In a cluster,
each agent node runs its own runtime. Deployment can place Formation on a
primary and standby, and point nodes to the same Files catalog and storage.
The promotion policy and file availability during a split remain design
questions. These deployment roles use the same Wingman monorepo.

## Decisions to discuss

- **Agent templates.** One option is a template ID and provider settings
  in TOML, with a path to a Markdown instruction file. Decide
  whether an instruction edit takes effect on the next turn or only in a new
  conversation.
- **Learning.** Decide how observations enter Hive Memory and how tentative
  dictionary entries become confirmed or are corrected.
- **Provider control.** Use the documented Codex app-server and OpenCode ACP
  stdio interfaces. Claude Code's documented bidirectional CLI interface is
  print mode with streaming JSON. Confirm its session and interrupt behavior
  on an installed version before implementing support. Keep protocol details
  at the connector boundary.

## Communication discussion

The [communication spec](../SPECS/WINGMAN.md#communication) establishes
DM-only access to user-facing coordinators, dedicated platform accounts, and
one conversation per user and agent across platforms.

Keep a single ordered history for the user and agent. The receiving account
identifies the agent. Each node uses the
same mapping of Discord and Telegram usernames. The user is responsible
for keeping the handles current on every node. The adapter
supplies the sender's platform, username, and originating DM. Once Wingman
resolves the sender to the configured user, a message from either app
continues the same conversation. Keep the originating DM with each user
message for direct replies. Track the user's most recent inbound DM within
that conversation to route agent-initiated messages.

### Nonblocking follow-ups

The current DM spec is sufficient to begin adapter work. Revisit these cases
as the relevant behavior is implemented.

- **When a direct reply ends.** A user asks for a review on Telegram, gets
  “I’m working on it,” then messages the coordinator on Discord. Is the
  finished review the answer to the Telegram request or a new follow-up?
  One option is to keep the requested answer on Telegram even after an
  acknowledgment, and route later reminders and additional feedback to the
  most recently used DM.
- **Unavailable destination.** What happens to a reminder before the first
  DM, or to a reply when the chosen DM is unreachable? One option is to keep
  it pending. Decide when to retry and whether the destination can change.
- **History and files over time.** If a CLI session restarts or runs out of
  context, what must Wingman restore from the shared history? If a user
  later edits a message, deletes a file, or its platform download link
  expires, decide what the agent can still quote or reopen.

Account type, attachment handling, and voice interaction remain open. Revisit
Discord voice rooms separately if the scope expands beyond one-to-one DMs.

## Verification

Create task A and verify that Formation pushes the initial payload to its
Assignee. Push the submission to the Tester and its findings to a Fixer
with no chat account. Have the Fixer ask a question and pause. Let the same
agent work on task B and restart the harness. Post the answer on A and
verify that Formation dispatches the Fixer with A's context and the answer
without any agent polling or starting its own turn.
Check that B's unrelated files and context stay out of A. If A cannot
resume, verify that Wingman reports the failure on A. Repeat with a
coordinator that has a private DM and verify that only the material it
shared on the task reaches the task turn.

Exercise all six valid role arrangements, including a self-testing assignee
with a separate fixer. Reject a lone tester, a lone fixer, and edits to
fixed roles. Trace a Direct task to Done and Failed. On tested tasks,
trace Testing directly to Done on a first pass and after two rounds of
findings. Verify that the Tester's Done entry records the test result and
identifies the accepted submission. Verify that a dedicated
Fixer can move the task directly from Fixing to Failed, with a recorded
reason and no Tester turn queued. Check the author, acting role, and
submitted output on every handoff, including when one agent fills all roles.

Have the working agent choose Paused during initial work, testing, and fixing. Check
the reason, restored phase, and agent on resumption. Have the user
resume work stopped by an authorized agent, then have an authorized agent
resume work stopped by the user. Verify that an agent lacking authority
over the work can neither stop nor resume it. Verify that a queued retry respects an
active stop. Simulate a provider safety stop during a turn. Verify that
the whole task becomes terminally Blocked and pending turns and retries
cannot run. Any later attempt must start from scratch on a new task with
brand-new agent instances.
Stop and resume during Testing and verify the same Tester continues.
Repeat after Fix Submitted and verify the pending handoff reaches the Tester
once. Stop an already Paused task and verify resume restores its reason.
Stop a resumed task again and check that the first cutoff cannot cancel it.
Exercise explicit cancellation while active or stopped, and expiry of the
current cutoff. Verify that Cancelled is final and late worker results
cannot advance the task.

For each ordinary handoff, verify that Formation records the outgoing
turn’s outcome and ends that turn before the next worker starts. Separately,
trace an [assignee replacement](../SPECS/WINGMAN.md#replacing-an-assignee)
and check that work on the linked successor begins after the prior assignee stops.

Trace a document through the planned single-node and two-node deployments.
A user uploads it and a coordinator references the stored file in
`payload.attachments`. Check that the harness builds the assignee's prompt
from the title, description, and attachment references, with routing metadata
outside the payload. Attach the same bytes under another name and verify
that the upload is skipped and both attachments retain their supplied names.
Have the Assignee submit a file, then edit its local copy under the same
name. The Tester must retrieve the originally submitted bytes. Attaching
the changed file must produce a different hash. An interrupted upload
must not publish an attachment to a missing file.

Append a specialist's answer with a file while the assignee works, a second
comment between submission and review, and a text-only comment during testing.
Check that the assignee sees the first answer in context and the tester sees
the intervening and live updates in order. During a fix, append an updated
example and check that the fixer sees it in context. Verify that authors
and attachment references survive every handoff.

Test two disconnected nodes with distinct agent chat accounts and the same
user entry. Give the user different Discord and Telegram usernames. Each
node should resolve both usernames to the same Wingman user using its local
configuration. Message one coordinator on Telegram and the other on Discord.
Verify each keeps its own history and last-used DM through reconnection.

Send identical text from the same user on Telegram and then Discord. Verify
that the node processes both messages in arrival order and records Discord
as the most recently used DM for that conversation.

For chat routing, simulate a user sending a file on Telegram and then asking
about it on Discord before the Telegram reply is ready. Deliver the pending
reply to Telegram. Immediately trigger a reminder and verify it goes to
Discord, the user's last inbound DM. The reply to the Discord question
should arrive in Discord and use the file without reposting it.

Run the foundation tests with temporary SQLite files. Exercise each installed
CLI with a disposable working directory before recording live provider
support. Use simulated protocol frames for connector regression tests. Add
live DM checks as each adapter is implemented. Voice checks can follow if
voice enters scope. Start with one process and SQLite. Reconsider Redis
when a measured workflow needs cross-process event delivery.
