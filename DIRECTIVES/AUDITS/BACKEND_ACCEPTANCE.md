# Backend acceptance checkpoint

Historical checkpoint: 2026-12-06, implementation through `04bf290`, stages 1–8.
The final 2026-12-07 backend run passed all 466 checks with no skips. Stages 9–10,
independent wheel installation, all six clients and the final remote-inclusive
deployment also passed. See [final acceptance](FINAL_ACCEPTANCE.md) for current
evidence and the retained proposal/connector qualification boundaries.

## Recorded runs

- Full backend suite at `9dd3300`: **462 passed, no skips**, including real
  OpenCode/Codex turns, two-node review/fix, follower delivery and 10,000-record
  reads. Report: `/srv/build/wingman-implementation/backend-stage8-acceptance-20261206.xml`.
- Subsequent API-schema and UTC-session fixes: **58 passed** across the common
  backend suite, historical Task detail, Conversation reads, Config and Commander.
  Report: `/srv/build/wingman-implementation/backend-contract-followup-20261206.xml`.
- Each service wheel installed in a separate environment without the other
  service packages and passed its own real HTTPS/prefix startup check.
  Reports: `/srv/build/wingman-implementation/isolated-{hangar,formation,file-store}-20261206.xml`.
- The separately installed database wheel produced identical canonical-install
  and forty-migration schemas and lookup seeds.

The node integration runs use two isolated hostname/workspace namespaces with
real SSH, TLS and WSS on one physical test host. Telegram and Discord checks use
isolated transports; they send no messages to production accounts.

## Plan reconciliation

Test paths below are relative to `backend/`. Their assertions cover the behavior
listed, rather than only endpoint availability.

| Plan | Accepted behavior exercised | Evidence |
| --- | --- | --- |
| `BACKEND.md` | Independent service startup, HTTPS/prefix deployment and packaged entry points | `tests/test_https_processes.py`; separate wheel environments above |
| `BACKEND.md` | Canonical/migration equivalence, frozen migration checksums, populated upgrade and service-owned write grants | `tests/test_migrations.py`, `tests/test_grant_upgrade.py`, `services/formation/tests/test_populated_upgrade.py` |
| `BACKEND.md` | Operation IDs, timing, retry/error categories and exclusion of messages, credentials, raw URLs and file bytes from operational logs | `tests/test_diagnostics.py` |
| `BACKEND_API.md` | Service/version checks, CORS, published success/error shapes, pending Config, revision conflicts and idempotent replay | `tests/test_client.py`, `tests/test_http.py`, `tests/test_config.py`, `tests/test_receipts.py` |
| `BACKEND_API.md` | Stable bounded pages, expiry, filter-bound cursors and structured UTC timestamps | `tests/test_paging.py`, `tests/test_database_session.py`, `services/formation/tests/test_backend_scale.py` |
| `FILE_STORE_BACKEND.md` | Disk and S3-compatible storage, concurrent immutable publication, checksum rejection, interrupted upload cleanup and verified downloads | `services/file_store/tests/test_storage.py`, `test_s3.py`, `test_api.py`; `tests/test_https_processes.py` |
| `FILE_STORE_BACKEND.md` | Bounded text/raster preview, unsafe/unsupported content, unavailable originals, catalog and Commander counts | `services/file_store/tests/test_preview.py`, `test_catalog.py`, `test_api.py` |
| `FILE_STORE_BACKEND.md` | Alias backfill from real Hangar/Formation records and exact historical Library/file citations | `services/formation/tests/test_real_attachment_alias.py`, `test_library_api.py`, `test_two_node_review_native.py` |
| `HANGAR_BACKEND.md` | First-use SSH approval, changed key, wrong identity, expiry, duplicate add, protected Main and removal/assignment races | `services/hangar/tests/test_preflight.py`, `test_node_commands.py`, `test_membership_processes.py`, `test_removal_race.py`; Formation retirement tests |
| `HANGAR_BACKEND.md` | Catalog add/clone/edit/retire, compatibility checks, live-reference protection and immutable bound revisions | `services/hangar/tests/test_catalog_commands.py`, `test_catalog_race.py`, `test_catalog_api.py` |
| `HANGAR_BACKEND.md` | Distinct lifetime threads, restart, settings changes, ambiguous delivery, timeout, safety stop and confirmed thread loss | `services/hangar/tests/test_creation.py`, `test_harness_runtime.py`, `test_harness_native.py`, `test_codex_native.py`, `test_codex_hangar.py` |
| `HANGAR_BACKEND.md` | Original DM preservation, arrival ordering across platforms, complete attached-file admission, direct-reply routing and last-used follow-up routing | `services/hangar/tests/test_chat_ingress.py`, `test_chat_transfer.py`, `test_chat_service.py`, `test_chat_outgoing.py` |
| `HANGAR_BACKEND.md` | Dictionary/knowledge lineage from original Commander input only, tentative/confirmed interpretations, corrections and cross-agent recall | `services/hangar/tests/test_shared_memory.py`, `test_memory_native.py` |
| `HANGAR_BACKEND.md` | Ended-agent transcript search, repeated entries, anchored windows, stable older/newer paging and Task links | `services/hangar/tests/test_conversation_api.py`; `services/formation/tests/test_transcript_delivery.py` |
| `HANGAR_BACKEND.md` | Node-targeted Config, observable handle drift, missing-versus-zero token usage and UTC completion-day coverage | `services/hangar/tests/test_hangar_config.py`, `test_hangar_commander.py`, `test_membership_processes.py` |
| `FORMATION_BACKEND.md` | Project/PM binding, resources, Project/Shared Libraries, coherent indexes, concurrent edits and immutable prior citations | `services/formation/tests/test_project_api.py`, `test_library_api.py`, `test_real_attachment_alias.py` |
| `FORMATION_BACKEND.md` | Atomic immutable worker assignment, competing creates, role presets and serial testing/fixing rounds | `services/formation/tests/test_task_create.py`, `test_task_schema.py`, `test_review_lifecycle.py`, `test_two_node_review_native.py` |
| `FORMATION_BACKEND.md` | Frozen scope, ordered appendages, phase-preserving pause/resume, twelve-hour user-stop cutoff, safety block and replacement gating | `services/formation/tests/test_frozen_scope.py`, `test_task_annotation.py`, `test_task_stop.py`, `test_task_cancel.py`, `test_provider_safety.py`, `test_replacement_recovery.py` |
| `FORMATION_BACKEND.md` | Historical detail, six board lanes, same-assignment filters, first-Done cohorts, elapsed seconds, coherent drill-downs and Commander totals | `services/formation/tests/test_task_history_revision.py`, `test_task_board.py`, `test_task_catalog.py`, `test_task_reports.py`, `test_commander.py` |
| `BACKEND_DISPATCH.md` | Complete registration, exact durable replay, acceptance/start/result boundaries, ordered steering, stop confirmation and node-removal fences | `services/formation/tests/test_runtime_registry.py`, `test_runtime_tls.py`, `test_direct_task_native.py`, `test_hangar_update.py`, `test_hangar_stop.py`, `test_retirement_fence.py` |
| `BACKEND_DISPATCH.md` | Follower lifetime limits, ordered notices, duplicate suppression, Conversation-first admission, uncertainty and explicit follower updates without worker transitions | `services/formation/tests/test_task_follower.py`, `test_follower_notice.py`, `test_hangar_notice.py`, `test_follower_native.py`; [follower decision](DECISION_LOG.md) |

## Boundaries still tracked

| Item | Current disposition / remaining check |
| --- | --- |
| Claude Code | Installed CLI and programmatic handshake were inspected. This host has no authenticated Claude access. It is not an available runtime connector; authenticated turn/control qualification remains unrun. OpenCode and Codex have native execution evidence. |
| First PM request and worker-question relay | The plan explicitly labels these workflows as proposals. They remain unimplemented. Ordinary Task creation, following and agent API updates work without approving those proposals. |
| Ordinary connector errors | The original error and uncertain delivery remain inspectable. No automatic retry/continuation workflow has been invented. |
| Permanently stalled attached files | Preserve the original message and ordering, expose the stalled transfer and retry state. No new discard/skip policy has been invented. |
| Stage 9 | Passed; Hangar web/CLI acceptance records and final deployment cover the previously deferred checks. |
| Stage 10 | Passed; Formation web/CLI acceptance records cover the previously deferred checks, including same-snapshot comparison and final six-theme form captures. |
| Final integration | Passed; `FINAL_ACCEPTANCE.md` reconciles all twelve plans, clean installs/migrations, six clients, remote TLS/prefix access, scale/accessibility and the real two-node Task/Conversation/file/board/report journey. Client checks supplement the backend ASGI coverage. |
