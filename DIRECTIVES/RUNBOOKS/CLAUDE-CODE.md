# Claude Code engine (opt-in)

Implemented from official documentation, live Claude Code behavior unverified.
No Claude executable, authentication command, account lookup, credential read, or
provider/model call was used to implement or validate this feature. Offline
contracts establish Wingman behavior only. Live verification is future operator
acceptance work, not a publication gate. OpenCode's separate live-verification
limitation is unchanged.

## Documentation and assumptions

Primary Anthropic documentation accessed 2026-11-09:

- https://code.claude.com/docs/en/headless — `claude -p`, text/JSON/stream-json output, continuation and noninteractive failure behavior.
- https://code.claude.com/docs/en/cli-reference — documented input/output formats, explicit session selection and permission options.
- https://code.claude.com/docs/en/agent-sdk/python — `ClaudeSDKClient`, `ClaudeAgentOptions`, `tool`, `create_sdk_mcp_server`, message classes, connect/query/receive/interrupt/disconnect lifecycle.
- https://code.claude.com/docs/en/agent-sdk/streaming-output — partial message streams and the documented `claude_agent_sdk.types.StreamEvent` import.
- https://code.claude.com/docs/en/agent-sdk/sessions — durable conversation history and explicit resume; sessions do not undo file effects.
- https://code.claude.com/docs/en/agent-sdk/permissions — hooks precede allow rules; `allowed_tools` alone does not restrict available tools.
- https://code.claude.com/docs/en/agent-sdk/custom-tools — Python in-process MCP tools and streaming input.

The CLI's headless interface is suitable for batch input/output, but this adapter
uses the documented Python SDK for bidirectional tools and interruption. Wingman's
private JSONL messages are translated to SDK methods; they are never sent as
invented Claude CLI control frames. Input is a documented async stream of user
message dictionaries; output uses typed SDK messages, not guessed JSON events.

The optional worker requires `claude-agent-sdk >=0.2.158,<0.3` in the execution
host's configured Python environment and an existing compatible Claude Code CLI.
This is a documentation-based target range, not a compatibility certification for
every release. No SDK/CLI version was installed or executed here. The operator
must record exact SDK and CLI versions before future acceptance. The worker
checks SDK package metadata without running Claude at thread creation. Explicit
`cli_path` prevents automatic selection of an SDK-bundled executable. Unsupported
options or missing CLI/auth fail the job; there is no installation, login, guessed
model, provider fallback, automatic retry of the Wingman prompt, or profile rewrite.

## Configuration and activation

All existing agents and default selections remain Codex. Only named specialists
can select `claude`; Butler, masters, maintenance and CorporateFixer retain their
existing engines. New engine/model selections are immutable after a thread or
job exists; create a fresh named instance to change them.

The operator may add these nonsecret fields to an existing host entry in ignored
`hosts.local.json` after the reviewed deployment:

```json
{"claude_enabled": true, "claude_bin": "claude"}
```

`claude_enabled` defaults to false and must be the JSON boolean true. `claude_bin`
is the operator's existing executable name/path. The host's existing `python`
field must select an environment containing the optional SDK. For local and SSH
hosts, the worker uses that Python; no coordinator SDK import is required. Install
optional dependencies through the operator's normal uv-managed environment,
without changing Wingman's locked default environment. Wingman does not perform
installation or authentication. Existing legitimate CLI authentication must be
available under the assigned account. Provider credentials from the coordinator's
environment are filtered out, so environment-only API-key setups are unsupported
by this adapter. Never put credentials in source, host examples or settings proposals.

A named runtime preset in the same ignored host configuration can be:

```json
{"agent_runtimes": {"sample/BackendCoder/claude-review": {"engine": "claude"}}}
```

An optional `model` string is passed unchanged to the SDK. Omit it to use Claude
Code's installed default; no model ID is assumed or queried. `effort` selection is
unsupported and rejected. Presets are consumed when the normal Wingman masters
create that named specialist. Updated `wm_spawn` also accepts `engine: "claude"`
and optional `model`. Creation stays idle; only a normal durable job invokes the
engine. No background provider probes or automatic model calls occur on startup,
health checks, configuration load or spawn. A disabled host fails a Claude job
without starting the CLI. Operator activation/restart follows normal operations;
this maintenance change does not enable hosts or restart services.

Deploy `claude.py` and `claude_worker.py` with the reviewed runtime, and deploy
`claude_worker.py`, `opencode_worker.py` and `remote_launcher.py` together on SSH
hosts. The Claude worker reuses only the private stdio framing of the OpenCode
worker; it does not run an OpenCode server. No public or local HTTP server is
created for Claude. Standard SSH account verification and host capacity apply.

## Capabilities and gaps

| Area | Behavior |
| --- | --- |
| Ownership | One worker per named agent; stale/foreign transport callbacks are rejected by the runtime. |
| Session identity | `claude:<UUID>` persisted in the existing agents table before model work; host-local private manifest binds UUID to agent name, project directory and model selection. |
| Persistence | Initial SDK `session_id`, subsequent explicit `resume`; no most-recent-session lookup, fork, migration or cross-engine conversion. SDK retains its own transcript; Wingman never reads auth files. |
| Jobs and routing | Existing durable inbox, job claims, configured project host, capacity and bounded host reconnect remain in use. Loss of the host does not relocate work. |
| Recovery | Interrupted Claude jobs fail with outcome unknown and notify ProjectMaster; they are never automatically replayed. Manifest is marked used before prompt submission. Missing/incomplete transcripts fail resume rather than silently starting fresh. |
| Output | Text blocks update the agent message; metadata-only stream progress, SDK version, selection and terminal status are recorded. No raw tool arguments or provider stderr are logged. |
| Cancellation | Exact thread/turn checked, SDK `interrupt()` acknowledged, response drained through `ResultMessage`; only an acknowledged abort is marked interrupted. Unknown/failure outcomes remain failures. |
| Lifecycle | SDK connect/query/receive/disconnect share one task; shutdown interrupts then cancels/unwinds the SDK context. Outer owned transport cleanup retains bounded TERM/KILL behavior. Abrupt SSH loss or forced kill cannot prove all remote effects stopped; inspect before retry. |
| Wingman tools | In-process MCP handlers forward through the existing identity/role/project dispatcher and transactional tool-call records. No separate database, credentials or public MCP endpoint. |
| Native tools | Only Read, Write and Edit, with PreToolUse rejection of paths outside the assigned project, traversal, symlinks, private configuration and common secret locations. These hooks are cooperative filesystem checks, not OS isolation against concurrent filesystem changes. |
| Unsupported | Shell commands/builds/tests, native search/glob, web, images/audio input, native interactive questions/approvals, hidden subagents, plugins, skills and external MCP servers. Report capability blockers through Wingman. |

`setting_sources=[]`, `strict_mcp_config=True`, an explicit native tools list,
custom system instructions and a deny hook keep this worker independent of
user/project tool configuration. Managed endpoint policy still applies. Unknown
tools and approval requests are denied. No `bypassPermissions` or insecure server
mode is used. Native file tools cannot be used to claim execution evidence.

SDK custom handlers do not provide the native tool-use ID. Wingman generates a
request ID per dispatch, retaining dedupe for that dispatch only; it does not
claim dedupe across reconnection or resubmission. Side effects might already have
happened when a response is lost. A retry requires inspection and explicit normal
operator authorization. A newly allocated manifest is not proof Claude created
a transcript. If authentication failed before one exists, use a fresh named
instance after the operator remedies installation/authentication.

## Offline validation and future acceptance

Focused synthetic contracts cover default-disabled startup/import behavior,
selection/schema compatibility, session ownership/resume, terminal failure and
interrupt draining, scoped tool forwarding and interrupted-job recovery. These
checks do not exercise the SDK, its underlying CLI, authentication or a provider.
The default startup check uses agents and Telegram disabled. No full suite or
live provider acceptance is required for this documentation-based revision.

When the human later authorizes live acceptance with an existing installation:

1. Record exact CLI/SDK versions and confirm the assigned account, project host
   and configured capacity. Operator verifies legitimate authentication privately;
   never copy credentials or run login on their behalf.
2. Enable only the chosen host and create one fresh named Claude specialist via
   the normal human Telegram workflow. Authorize a bounded disposable task within
   its project; confirm selected model, session ID and native/MCP tool results.
3. Verify a follow-up resumes the same session, a second agent cannot attach to
   it, out-of-project file requests are denied, and ordinary Wingman role/project
   checks still reject unauthorized coordination actions.
4. Interrupt a controlled task and inspect durable job state and files. Verify
   disconnected-host/restart recovery reports outcome unknown, retains identity
   and host placement, and does not replay side effects automatically.
5. Verify an ordinary Codex job, an independently authorized OpenCode job, and
   working Telegram/voice paths remain functional. Record actual evidence and
   remaining gaps without treating this checklist as proof already obtained.

Until those checks are authorized and performed, retain the status:
**implemented from official documentation, live Claude Code behavior unverified**.
