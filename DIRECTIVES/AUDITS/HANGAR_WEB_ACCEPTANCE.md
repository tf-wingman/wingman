# Hangar web acceptance

Final qualification passed, 2026-12-07: all 62 browser checks, the native
two-node checkpoint and Buran browser reads/Config restoration. See
[final acceptance](FINAL_ACCEPTANCE.md) for the clean six-client deployment and
qualification boundaries. The earlier Stage 9 evidence is retained below.

## Recorded checks

- **60 browser fixture checks passed**, including six-theme wide/narrow catalog
  forms, transcript reads, Config conflict review and Commander coverage.
- **One additional keyboard-only journey passed**: narrow membership probe,
  fingerprint challenge, Escape/focus restoration and ended-instance inspection.
- TypeScript checks, ESLint and independent Hangar production builds passed.
- The last complete shared-client regression passed **24 File Store and 35
  Hangar checks**. Later theme expansion passed all 60 Hangar checks. The later
  shared Config effective-value correction passed File Store's conflict check.

| Plan item | Browser fixtures | Live evidence |
| --- | --- | --- |
| Cluster overview | Bounded pages; offline, stale and ended records; retained reads after failure; cursor expiry; URL/history restoration | Main and Secondary served distinct SSH identities, hostnames, registries and coding-tool threads. |
| Membership | Explicit fingerprint approval; missing installation; changed key; expired probe; duplicate add; Main protection; blockers; pending and uncertain retries | Browser admitted the preinstalled Secondary through real SSH and HTTPS. Separate lost-response injection forwarded the real add, dropped its response and replayed the identical key/body/precondition. Membership advanced once, from revision 1 to 2. |
| Catalogs | Both field schemas; clone/edit/retire; protected built-ins; unsupported models; conflicts; live references; six-theme dialogs | Browser cloned and edited a qualified Codex profile and a Drone-derived group, retired the unused group, and preserved the built-in sources. A bound Codex instance retained harness revision 2 after the profile advanced to 3. |
| Conversations | Server filters, exact repeated text, hit anchors, adjacent pages, new-entry scroll preservation, empty transcripts and expired snapshots | OpenCode on Secondary and Codex on Main completed real Direct Tasks. Browser searched the stored output by Task and keyword, then opened its input/output and Task references. |
| Operator pages | Exact Config target, draft retention, uncertain-write replay, departure protection, per-node drift and independent token coverage | Browser changed Secondary's heartbeat interval and read revision 2 directly from that node. Commander matched the real two-provider totals. Both providers reported usage in this run; missing usage remains covered by deterministic backend/browser fixtures. |
| Historical retirement | Hosted instances and idle Coordinator shown; blockers remain visible | After confirmed worker-thread loss and Formation acknowledgement, the browser retired Secondary and its idle Coordinator, then opened the ended worker and retained Conversation. |

The live deployment used Hangar backend package `0.1.0`, API major `1`, a separate
HTTPS static origin, and no other running webapp:

- Web: https://127.0.0.1:58433/hangar-console/
- Main API: https://127.0.0.1:43987/hangar/api/v1
- Secondary API: https://127.0.0.1:49039/hangar/api/v1

Full live artifacts:
`/srv/build/wingman-implementation/hangar-web-live-vfg8cwa7/qualification.json`.
Lost-response artifacts:
`/srv/build/wingman-implementation/hangar-web-live-xcan_g5b/qualification.json`.
Adjacent files retain screenshots, browser traces and the owned Task/Conversation
evidence. Test databases, services and owned coding threads were cleaned up.

These are two genuine Linux host/workspace namespaces on **one physical
machine**, with the browser outside both. Deployment across physical fleet
computers remains part of final remote-deployment validation. The final goal
also retains the clean-install/upgrade and complete six-client checks.

During test development, the runner's wrong Task-history endpoint was corrected
to `/history`; its hostname command was replaced with the installed Python
interpreter because this machine has no `hostname` executable. Those failed
attempts are not counted as passing acceptance runs.

Formation integration follow-up, 2026-12-07: transcript windows now accept an
entry UUID as `around_entry_id`, separately from the existing sequence anchor.
The web route `?entry=<UUID>` resolves and highlights that exact record and
survives reload. The targeted backend Conversation file passed all three tests,
and the Conversation browser file passed all eleven checks, retaining numeric
anchor, paging, incoming-entry and six-theme coverage. Mixed anchors/cursors
are rejected and an unknown entry UUID returns 404. This change does not replace
the final live cross-service and physical remote-deployment checks.
