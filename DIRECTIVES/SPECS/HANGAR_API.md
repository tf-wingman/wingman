# Hangar API payloads

## Instance directory

`GET /instances` accepts `lifecycle=open` or `lifecycle=ended` along with the other
instance filters. Open instances include idle, provisioning and unreachable instances.
The lifecycle filter is part of the snapshot scope and travels with each page request.
An instance with a pending provider request exposes `waiting_for_decision`.

## Coding turn admission

`GET /instances/{instance_id}/coding` returns the current `actions` array,
the active `turn` receipt, the most recent Coding receipt, or null, and the lifetime worker
`task_id` or null. The `send` action is available when Hangar can admit a
direct turn. Hangar rechecks it during admission.

`POST /instances/{instance_id}/turns` accepts a Commander message for a Direct
Coding instance, Wingman or a Coordinator. The UUID in the `Idempotency-Key`
header identifies one submission. The body contains `text` and optional
`attachments`, an array of File Store `{hash, filename}` references. Hangar
admits the turn on its owning node and returns `202` with `request_id`,
`instance_id`, `conversation_id`, `input_entry_id`, `output_entry_id`,
`state`, `error_code`, `stop_reason` and `created_at`. For example, send
`{"text":"Verify the change","attachments":[]}` with
`Idempotency-Key: 24b43c20-740c-46a8-b5f7-6435051930db`.

`GET /instances/{instance_id}/turns/{request_id}` reads that receipt from any
node in the cluster. Replaying the same request returns its recorded state.
The input's Conversation entry exposes `commander_text` alongside the exact
prepared `text`. The result stays in Conversation and the caller can detach
after admission. Earlier unprepared chat input takes precedence on the same
instance.

For a running Coding turn, `POST /instances/{instance_id}/turns/{request_id}/steer`
accepts `{"text":"Focus on the failing check"}`. The corresponding
`/interrupt` action accepts `{}`. Each action uses its own UUID idempotency
key, separate from the turn's request ID. Both return `202` with `instance_id`,
`request_id`, `action`, `state`, and a nullable `input_entry_id`.
The state is `requested`, `delivered`, `target_finished`, `unsupported` or
`uncertain`. Recover a lost control response by repeating the same request.
An interrupt request is distinct from the turn's final stop reason.

For Wingman and Coordinator Coding turns, Hangar provides a stable Formation
`Idempotency-Key` based on the turn ID. The agent uses that key for the
Project creation command and for the first request to its Project Manager.
Formation scopes the two receipts by actor and operation. The turn's optional
`project_launch` carries the committed Project ID and name, plus the linked
request ID, delegation state and error when a request was accepted. The
Project receipt stays visible if delegation fails or a request was never
accepted.

Coding state and live snapshots include recent `requests` for the current
turn. A request contains `id`, `request_id`, `question_entry_id`, `prompt`
with `title`, `detail`, `choices: [{id,label}]` and `allow_text`, `closed`, nullable
`choice` and nullable `answer_entry_id`. Answer a pending request with
`POST /instances/{instance_id}/turns/{request_id}/requests/{id}/answer` and
`{"choice":"<offered choice id>"}`. Prompts with `allow_text` also accept
typed non-secret responses. A UUID idempotency key identifies one
answer. The first committed answer wins and the same key recovers its receipt.
A second decision receives a conflict. A restart closes requests whose native
execution cannot be confirmed.

`GET /instances/{instance_id}/events` opens a server-sent event stream routed
to the owning Hangar. A `snapshot` event contains the Coding state and the
bounded live `text` for its turn. Its SSE `id` identifies that snapshot.
Each connection begins with a fresh snapshot, including on reconnect with
`Last-Event-ID`. When the turn has an `output_entry_id`, read that committed entry
from Conversation and replace the live text. An `unavailable` event carries
a standard API error if the owning Hangar could not provide the stream.

Snapshots may include a `work` summary containing the request ID and observed
counts of changed files, file operations, commands, failed operations and
omitted records, plus the current operation when known. Conversation exposes
the settled summary on the outcome entry. Read details via
`GET /instances/{instance_id}/turns/{request_id}/work`. The owner supplies live
details and any reachable peer can read the settled report. A missing report
returns null. A report lists up to 32 ordered observations, each with an ID,
kind and state. File operations can list up to 16 paths and their patch
excerpts. Command observations can include the command, exit code and output
excerpt. Excerpts are capped at 4 KiB and use an ellipsis when truncated.
Unknown outcomes and unavailable excerpts remain explicit.

## Task input over the Formation connection

Each request carries a stable `dispatch_id`, the operation (start a turn or
update an active turn), Task ID, Agent Instance ID, source entry ID, and the
existing Task or appendage payload. For an update, include the target turn’s
start dispatch ID. These identifiers are routing metadata outside the payload.

For a Tester or Fixer turn start, the dispatch also carries the recipient role,
the frozen scope revision and its contents, and the Task history entries
required by the [handoff contract](FORMATION_TASK.md#tester-and-fixer-handoffs).
This context accompanies the triggering appendage. Its payload retains the
two fields `comment` and `attachments`. A resend with the same dispatch ID
uses the same revision, entries, and file references.

Hangar’s acknowledgement carries the same `dispatch_id` and its recorded
delivery state. The acknowledgement and recovery rules are defined in
[Dispatch retries](CODEBASE.md#dispatch-retries).
