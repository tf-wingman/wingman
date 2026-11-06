# Automatic SSH recovery — November 5, 2026

User request: recover the remote worker, restart Wingman, and keep periodically trying SSH whenever the
host is lost. The previous runtime left a dropped host offline until a manual restart.

## Initial observation

Wingman reported the remote worker offline after an owned transport exit; no retry loop existed.
Strict SSH to the same pinned address already succeeded and the remote worker had no remaining Wingman
launcher. The original transport-drop cause cannot be established from retained diagnostics.
The missing reconnection loop explains why Wingman remained offline after connectivity returned.

There were two active Mac jobs and 22 queued jobs, with no active remote jobs. An SQLite backup
was saved using its backup API before stopping the coordinator. Product work, tickets and directives
were not edited or directly steered as part of this repair.

## Implemented behavior

- SSH hosts retry indefinitely after startup failure or transport loss. Delays start at five
  seconds and double to a maximum of sixty seconds between failed attempts. SSH retains strict
  host-key checking, five-second TCP connection timeout and transport keepalives. The complete
  app-server/model/mirror handshake has a twenty-second deadline.
- Before reconnecting, close the old transport, quiesce its callbacks and cancel its remaining
  job tasks. Requeue only that host's interrupted claims with a warning to inspect durable state
  and files. Three interrupted execution attempts remain the limit; connection failures do not
  consume execution attempts. Exhaustion reports a failure through ProjectMaster.
- Clear the recovered host's loaded-thread cache and transient turn completions, retain durable
  thread IDs and other-host sessions, and reject callbacks from replaced connections. A drop
  during initial mirror synchronization cannot accidentally publish the dead connection as ready.
- Scheduler resumes the host only after initialization, model discovery and mirror synchronization.
  Queued jobs stay on their assigned machine. Health exposes reconnecting/retry_attempts/next_retry_at,
  and the tracker displays retry countdowns while offline. Shutdown cancels pending reconnection.

## Measured validation

- Full suite: 28 passed on Mac (2.67 s) and the remote worker (2.55 s), with the existing Starlette/httpx
  deprecation warning. Added tests cover repeated failure/backoff/recovery, stale callbacks,
  per-host interrupted-claim recovery, unchanged offline execution attempts, bounded exhaustion,
  cancellation during connect, and loss during startup synchronization. JavaScript syntax passes
  using the existing nvm-managed Node executable.
- `scripts/smoke_reconnect.py`: isolated temporary SSH/app-server session was deliberately closed,
  automatically reconnected in 1.67 s using its one-second test interval, and executed a remote
  hostname command successfully. No product agents ran. See runtime/recovery-20261105/reconnect-smoke.json.
- Live deployed coordinator test: after confirming no remote product job was active, terminated
  only its owned remote-worker SSH transport. Health changed to offline with a scheduled retry,
  then reconnecting, then ready in 7.53 s with a new SSH PID. The Mac coordinator and Telegram
  remained online. See runtime/recovery-20261105/live-reconnect.json.
- Final startup race guard passed the expanded suite on both hosts and was deployed with a
  final coordinator restart. Health confirms Mac, the remote worker and Telegram ready with fresh polling.
  All twelve original agent/thread identities and all prior job records remain present. No new
  failed jobs or uncertain outbox sends; 229 completed, 21 queued and two active jobs at inspection.
  Both local product endpoints return HTTP 200. Tracker visibly shows both hosts ready.

Evidence and the before-repair database snapshot remain under the ignored
runtime/recovery-20261105 directory. No Telegram secret or Codex auth was copied to the remote worker.

SSH reconnection does not promise exactly-once arbitrary shell effects. Interrupted execution
still requires inspection of prior work, as carried in the recovery warning. A changed SSH key or
expired Codex login stays visibly offline and is retried; trust/authentication is never bypassed.
