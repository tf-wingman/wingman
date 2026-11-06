# Infrastructure validation — November 5, 2026

Historical initial rollout record. The subsequent two-host deployment is recorded in
TWO-HOSTS.md; its 23-test result and active the remote worker execution supersede the Mac-only limits below.

## Observed before production activation

- 13 focused coordination/HTTP tests pass on uv-managed CPython 3.15.2.
- The tests exercise tool replay and rollback, version conflicts, traversal/symlink escape,
  role/project isolation, persistent question replies, dependency/ownership/evidence gates,
  multiple specialist identities, per-agent serialization and parallel project claims,
  bounded restart recovery, uncertain outbound delivery, private-account authorization,
  update deduplication, reply correlation, Unicode Telegram chunks and HTTP inspection.
- Live installed Codex CLI 0.166.0 smoke test: initialized app-server, selected the account's
  advertised default gpt-6.1-sol, created an ephemeral test thread, received exactly one real
  dynamic-tool call, returned its result and observed completed turn status.
- Telegram getMe confirms the configured bot. getWebhookInfo reports no webhook. No separate getUpdates
  testing poller was used; production owns the sole polling connection.
- Browser UI verified on isolated fixture root /tmp/wingman/ui-preview, port 4521:
  project selection, ticket navigation and inspector show description, acceptance, ownership,
  evidence placeholder and comments. Screenshot visually inspected for spacing/contrast.
- The native Telegram account and bot profile matched the authorized configuration.
- Optional Linux SSH probe failed host-key verification. No host-key settings were weakened
  and no remote deployment is claimed. Production uses independent concurrent Codex threads on Mac.

## Limits

Fixture coordination tests do not establish model judgment, full Telegram conversations, or
actual generated-product acceptance. Those must be recorded from the separate real experiment.
SQLite transactions do not guarantee exactly-once arbitrary shell side effects or Telegram sends.
Cloud hosting, remote-host scheduling, security/DevOps audits and production banking certification
are not part of this observed validation.

## Activation boundary

Wingman launchd service was started after the above checks. From this point, development
Codex acts only as the authorized human through Telegram for product direction. It may inspect
the registry/rooms/products read-only and repair Wingman infrastructure, documenting repairs.

## Final observed state

The final suite passes 16 tests. A corrected live launchd restart retained projects, tickets and
thread identities, interrupted zero jobs and left both product PIDs unchanged and healthy.
A subsequent native Telegram message resumed Butler's existing thread and received an accurate
reply. See runtime/restart-verification.json, runtime/telegram-resume-verification.json and the
full TELEGRAM-EXPERIMENT.md record. Both generated pilots completed their independent acceptance
and coordinated J01 tests, with all six tickets accepted and human acceptance recorded.
