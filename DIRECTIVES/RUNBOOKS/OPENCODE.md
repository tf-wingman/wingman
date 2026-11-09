# OpenCode runtime (opt-in; live acceptance pending)

Wingman can provision named specialist agents with engine `opencode` alongside
its default `codex` agents. Butler, masters, CorporateFixers and maintenance agents
retain Codex. The existing scheduler owns every inbox job and applies the same
host capacity and one-active-job-per-agent rules. No additional Telegram poller is
introduced. OpenCode servers exist only for a catalog inspection or an active job;
Wingman stops them before releasing the job's capacity claim. Sessions remain in
OpenCode's own durable store and their prefixed IDs remain in Wingman's agents.

## Selection and controls

New master threads expose `wm_engine_models(project_id)` to inspect only connected
provider/model identifiers and variant names on that project's existing host.
This launches an audited, owned catalog process, not an inference turn. It never
returns provider options, authentication methods, credentials or configuration.
Do not infer the human's requested Terra model identifier from its display name.
Choose the canonical provider/model and medium variant from the installed catalog.
A missing model or variant blocks execution without falling back to another model.

Masters use `wm_spawn` with the existing project/role/instance fields plus `engine`,
`model` and `effort`. OpenCode requires all three selection fields. Selection is
immutable after the instance has a session or inbox job. Dispatch a ticket or send
an ordinary durable Wingman message to start useful work; spawning alone stays idle.
Tool results and status include engine/model/effort and durable job/session IDs.

Existing resumed Codex threads retain their original stored dynamic tool schemas.
They can still provision OpenCode using their original `wm_spawn` schema when the
operator configures a preset in the ignored host configuration's top-level
`agent_runtimes` map. Keys are complete named specialist IDs, and values contain
exactly `engine: "opencode"`, `model: "<catalog-provider>/<catalog-model>"` and
`effort: "<catalog-variant>"`. `wm_status` exposes applicable nonsecret presets.
Presets are applied only during spawning, never silently to an existing session.
This path preserves old Codex thread identities and stored tools. Catalog discovery
for old threads needs an authorized runtime inspection or a new master thread;
this change does not reset old master threads or pretend to update their schemas.
No presets or model IDs are enabled by this revision.

The optional host field `opencode_bin` selects the remote executable (default
`opencode`). `OPENCODE_BIN` selects the local executable. The reviewed deployment
must install `opencode_worker.py` alongside the updated remote launcher on target
hosts. Ordinary host sync does not deploy executables. Disconnected work remains
on its original host; no relocation or replacement login occurs.

## Adapter contract

This adapter targets the **OpenCode v1** HTTP server protocol. `/global/health`
must report `1.*`; other versions fail explicitly. Current official documentation
also describes v2 configuration, which is not claimed compatible here. The server
chooses an ephemeral loopback port and requires a random per-process HTTP password.
No password is persisted or returned. A private workspace Unix socket and an
instance token bind its stdio MCP bridge to exactly one owned agent session.
A host-local advisory lock prevents simultaneous servers for the same named agent.

Controls exercised by the implementation:

- Start: `opencode serve --hostname 127.0.0.1 --port 0`; readiness and version via
  `GET /global/health`, selection via `GET /provider`, bridge via `GET /mcp`.
- New session: `POST /session`, with the named Wingman agent as its title.
- Resume: `GET /session/:id`, exact workspace check, then acknowledged
  `POST /session/:id/abort` before sending another inbox message.
- Send: `POST /session/:id/message`, explicit provider/model, `variant`, build
  agent, role instructions and text parts. The terminal HTTP response determines
  success or provider failure; returned provider/model must match the selection.
- Status: `GET /event` SSE, filtered to the owned session; only event type, part
  type and status enter the controller. Text is retained from terminal messages.
  Stream loss is reported separately and terminal HTTP remains authoritative.
- Interrupt: exact owned session/turn check, then `POST /session/:id/abort`.
  An abort must acknowledge success; racing completion waits for that acknowledgment.
- Tools: local MCP initialize/list/call forwarded to the existing controller
  dispatcher. The bridge never accepts an agent ID from model arguments. The
  controller scopes calls to the live transport and persisted thread. Existing
  role authorization, transactions and stable-call replay protection apply.
- Close: abort active session, terminate owned server process group, escalate to
  kill on deadline, stop stream/tasks and remove private socket files. SSH EOF and
  signals trigger cleanup. Actual no-orphan behavior still needs live verification.

Runtime audit events include `agent.runtime`, `opencode.ready` (version/PID),
`opencode.selection`, completion/error and catalog start events. Selection evidence
separates the requested variant from any variant actually reported by OpenCode;
a catalog entry and submitted variant alone are not proof of provider reasoning.

No sandbox parity with Codex is claimed. The adapter is available only for ordinary
specialists, with the existing fleet boundary instructions. Native OpenCode tasks
and unexpected permissions are denied. Its standard app initialization and existing
provider login are used; the bridge does not inspect authentication files, change
user configuration, copy credentials or relocate user profiles. Existing OpenCode
configuration may contain integrations: this revision does not claim a separate
OS sandbox or isolation from all user-installed OpenCode plugins/MCP integrations.
Do not activate on an installation with unreviewed integrations.

Text input is supported. Images, native clarification UI, Codex approvals,
maintenance permissions, Codex-specific metadata APIs and transparent mid-turn
continuation are unsupported. On restart/disconnection, unfinished OpenCode jobs
fail with an uncertain outcome and notify ProjectMaster; they are **not replayed
automatically**. Inspect durable state/files before an explicitly authorized retry.
Sessions can be resumed for later jobs, but exactly-once arbitrary shell/file effects
across a crash are not promised. Stable MCP request replay is deduped within the
original bridge instance; new calls after restarting the bridge are new identities.

## Evidence and required activation acceptance

On 2026-11-09, host-local CorporateFixer preflights reported the following. These
are sandbox observations, not proof that host installations or logins are broken.

| Host | Located executable | Preflight blocker | Version/model/variant/session proof |
| --- | --- | --- | --- |
| mac | `~/.local/bin/opencode` | EPERM opening application profile log | Unverified |
| endeavour | `/usr/bin/opencode` | EROFS opening application profile log | Unverified |
| endurance | `/usr/bin/opencode` | EROFS opening application profile log | Unverified |
| atlantis | `/usr/bin/opencode` | EROFS creating application profile state | Unverified |

Do not repeat blocked probes, bypass permissions, redirect profiles to evade those
restrictions, copy auth data, or interpret an isolated empty profile as signed out.
Legitimately authorized application initialization on the assigned remote worker
is an activation prerequisite. Seeker cannot publish, restart or change production.
The reviewed publisher/operator must establish this prerequisite through the normal
activation path; an unresolved prerequisite is a live acceptance blocker.

Focused tests in `tests/test_opencode.py` use synthetic provider identifiers and
protocol doubles. They cover selection rejection, immutable engine configuration,
durable identity, dispatcher authorization/replay, session resume, native chunked
status events, cancellation, provider errors, owned cleanup, uncertain-job recovery
and runtime engine isolation. Selected existing Codex host tests cover its thread
selection, model/effort override, host scoping and reconnect recovery. These results
are local contract evidence, **not live OpenCode proof**.

After Hunter review and normal deployment/activation, the authorized operator must:

1. Inspect the installed nonsecret catalog and record actual version, host,
   canonical Terra provider/model ID and medium variant. If absent, stop with that
   exact blocker; do not substitute another model or default effort.
2. Through ordinary Wingman tools provision a named test specialist on the assigned
   remote host with that exact selection. Submit a bounded synthetic workspace
   task requiring a small file operation and `wm_status` interaction. Record the
   durable agent/job/session IDs, selected and reported model/variant, tool audit,
   output and file evidence. Do not use an ad hoc model subprocess.
3. Submit a later job to the same agent and prove it resumes the same session.
   Across an approved restart/reconnect, verify uncertain jobs are held for
   inspection, then resume with explicit authorization; check effects for duplicates.
4. Interrupt an owned bounded turn, induce a controlled failure, and verify terminal
   state and no surviving owned server/bridge processes. Check Codex agents still
   operate and host capacity and the single Telegram poller remain intact.

No live completion, cancellation, session persistence after an actual restart,
reported reasoning effort, or deployment outcome has been established by Seeker.

Primary references consulted (2026-11-09; installed version remains authoritative):

https://docs.opencode.ai/docs/server/

https://opencode.ai/docs/mcp-servers/

https://opencode.ai/docs/models/

https://opencode.ai/docs/config/
