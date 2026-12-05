# Backend contracts requested by the clients

The [webapps](../FE_SPECS/INDEX.md) and terminal clients consume the same service APIs. These are proposed reads, commands and persistence needs for implementation. The existing service API pages are placeholders. All paths below are relative to a service's versioned HTTPS base (`/api/v1` by default). Inter-service Task delivery keeps its [existing WebSocket](../SPECS/CODEBASE.md).

## Common contract on each service

| Operation | Request and response |
| --- | --- |
| GET /meta | Service kind, deployment ID/label, supported API major, server time, capabilities and configured public web bases for optional links. Hangar also identifies the serving node and cluster. Enables wrong-service detection and separate web/API origins. |
| GET /config | Accept scope (Hangar node ID or local service). Return typed keys, bounds/choices, units, default, effective and pending values, mutability, restart requirement and revision/ETag. Represent secret presence with a boolean. |
| PATCH /config | Target, changed keys, If-Match and idempotency key. Validate and apply the entire patch or return field errors. Reply with committed revision, apply status per key and restart-pending values. Report target unreachable without claiming success. |
| GET /commander | Service-local display identity, observation time, metric values/units/windows and daily UTC buckets. Distinguish zero, missing, stale and partial. Include coverage where a source can omit observations. |

Serve calls without authentication or authorization. Keep raw credentials in operator-managed deployment configuration. Permit configured browser origins and preflight for the required methods and headers. Supply web links separately from API addresses. Clients connect only to their chosen service to populate its screens.

Lists accept bounded `limit`, validated filters and opaque cursors. Return `items`, `next_cursor`, `as_of` and a stable order with an ID tie-break. Bind cursors to the filter and snapshot so refreshes and page turns cannot silently skip or duplicate rows. Expired cursors request a fresh first page. Support conditional GET or an equivalent change token for inexpensive visible-view refresh. Return UTC instants, stable IDs and human labels. A missing joined label preserves the reference.

Validation failures identify the field and reason (422), missing IDs return 404, revision preconditions return 412, and protected/in-use resources return 409 with blockers. Writes identify Commander and target scope. Replay of the same idempotency key/body returns the recorded outcome even when the original revision is now stale. Changed contents under the same key conflict. A transport failure may follow a committed change, so clients reconcile by retrying the same command or reading its recorded result.

Use the [shared PostgreSQL conventions](../SPECS/DATABASE.md). The proposed read models can be views or queries over owned facts. Add indexes or materialize summaries against measured plans. Service-scoped config needs an authoritative revision, pending/effective state and a change record of nonsecret edits. For existing file-backed settings, the owner serializes and atomically replaces the config file, tracks application by revision and reconciles after restart. Expose success only for the state actually reached. Keep secrets and SSH identity material out of client payloads, audit values and database copies. Theme selection is client-local.

## Hangar

### API

| Operation | Client contract |
| --- | --- |
| GET /nodes and /nodes/{id} | Cluster membership, SSH identity, role, HTTPS address, reachability, observed time, last-known instance counts and removal blockers. Mark never-seen, stale and offline explicitly. |
| POST /node-probes | Accept user/host/port, managed identity reference, expected HTTPS base and optional approved fingerprint. Return fingerprint challenge before using an unknown key. Verify pinned key, installed Wingman, returned node identity, cluster compatibility and HTTPS reachability. Return an expiring probe ID bound to the verified values. |
| POST /nodes and DELETE /nodes/{id} | Add consumes the verified probe, rechecks its binding and enforces unique membership. Remove checks membership revision, Main protection and registration/work blockers at commit. Return retirement outcome and preserve historical references. The control-plane operation uses server-side SSH for host verification and HTTPS for runtime facts. |
| GET /instances and /instances/{id} | Aggregate the registry by cluster, including idle and ended instances as filter choices. Filter by node, group, template and status. Detail includes workspace, bound definition revisions, connector/thread, model/effort, latest observed state and Conversation ID. Carry stale per-node state through partial outages. |
| GET /groups, /harnesses and item reads | Return a merged built-in/custom catalog, stable ID, origin, source revision, fields, constraints, usage and record revision. Group choices expose base responsibility and compatible template IDs. Harness choices expose installed connector capabilities and supported model/effort pairs. |
| POST to either collection or /{collection}/{id}/clones, PATCH or DELETE /{collection}/{id} | Add custom, clone a selected source revision with draft overrides, update by revision, or retire unused custom. Server rejects update/removal of built-ins and removal of referenced live definitions. Concurrent binding and removal must serialize. Conflicting active names identify the field. |
| GET /conversations and /conversations/{id}/entries | Search **all stored** Conversations by agent, node, platform, Task, entry kind, UTC range and indexed text. List latest timestamp, Conversation/agent IDs and matching entry anchors. Entries support around/before/after a sequence, stable paging in either direction, exact text, attribution, DM route/delivery state if applicable, attachment refs and Task entry links. |
| GET /commander and /config | Count registered non-ended instances and reachable member nodes. Bucket recorded input/output tokens by turn completion day over seven UTC days. Return reporting/total eligible turns. Config exposes target node, handle mappings, cluster drift summary and heartbeat interval. |

### Database and other state

- Persist node membership with unique active SSH identity, cluster role, host fingerprint, managed credential reference and runtime endpoint. Keep observations with timestamps independently of membership. Index cluster/role and node/latest observation. An unavailable node cannot erase an idle instance or its Conversation.
- Preserve registry identity and thread bindings. Index node/status, group and template. Store custom group and harness definitions in Hangar-owned versioned records with origin ID/revision, active name uniqueness, and retirement time. Ship stable built-in IDs with the code. Preserve referenced revisions or snapshots after upgrades. Enforce single-group membership, inherited singleton scope and Drone eligibility when binding. Index live instance references for removal checks.
- Retiring a Secondary atomically fences new assignments and checks outstanding work. Its required idle Coordinator may end with membership. Other live registrations, an active Coordinator or pending dispatch keep the node registered. Coordinate the fence with Formation's existing dispatch/registration path before confirming removal. A probe alone makes no membership change.
- Keep a Conversation directory per lifetime instance, including ended instances. Index by latest entry and agent. Enforce unique (conversation_id, sequence), index Task entry references, platform/time and entry kind. Full-text search indexes stored text with entry identity. Store attachment order, hash and original filename. Preserve transcript paging across repeated text or timestamps.
- Deduplicate token measurements per connector turn and instance. Keep input and output counts nullable, provider and completion time. Summaries count eligible turns even when the provider omits usage.

## File Store

### API

| Operation | Client contract |
| --- | --- |
| GET /files | One item per hash, including unreferenced objects. Filter by hash prefix or original name, media type, availability and first-stored bounds. Sort by size or first-stored time then hash. Return display alias, alias count, type, bytes and availability. |
| GET /files/{hash} | Immutable identity, media type, byte size, first stored time, availability and preview capabilities. GET /files/{hash}/names pages distinct known aliases. Accept an attachment filename as display context without changing the object. |
| GET /files/{hash}/preview | Return a capped inert text excerpt or a bounded validated raster preview, its type, truncation/encoding state, and preview limits. Enforce byte and decoded image dimension limits before rendering. Unsupported type returns metadata-only status. |
| GET /files/{hash}/content | Stream original bytes with length when known, integrity/hash algorithm, safe Content-Disposition name and availability errors. Separate preview failures from original retrieval failures. Never place storage credentials in a link. |
| GET /commander and /config | Distinct objects, logical bytes summed once per hash, available original count and daily new hashes. Editable preview cap with bounds. Expose backend kind and restart requirements. |

### Database and other state

- Maintain one object record per content hash with algorithm, bytes, media type, storage locator, first stored time and original availability. Store derivatives/readiness separately. Keep disk/S3 bytes outside PostgreSQL. Index first stored time/hash and size/hash for keyset paging.
- Preserve filenames on the originating attachment references. Supply the File Store catalog with a queryable alias projection from recorded references, including deduplicated uploads. Support initial backfill and idempotent updates keyed by source reference. Index normalized filename for search and hash for alias lookup. A file without references still appears. Unknown names fall back to the hash.
- Derive Commander aggregates from object rows or incrementally updated summaries. Check totals against deduplicated originals, including temporarily unavailable objects. Store service preview settings and revisions under File Store ownership.

## Formation

### API

| Operation | Client contract |
| --- | --- |
| GET /projects and /projects/{id} | Searchable names, IDs, PM identity, workspace, Task counts and any declared resources. |
| GET /board and GET /tasks | Board returns lane totals and the first bounded page per lane at one snapshot. Tasks pages a lane using that snapshot. Support project (omit for all), participant, role, assignment node, exact status, updated range and Done time range. Include ID/title/project, current status, active role/agent when present, prior phase and last change. Return filter choices including historical participants and nodes. |
| GET /tasks/{id} and /tasks/{id}/history | Current projection or revision selected by entry sequence. Return original three-field payload, fixed role assignments, latest status, pause/stop details and related/successor IDs. History entries include sequence, time, acting agent/role, appendage, transition, superseded entry, evaluated submission and external Conversation entry references as applicable. Page history independently of the detail header. |
| GET /reports | Accept project/participant filters and UTC calendar range. Return Done buckets, cohort size and median elapsed duration with unit, plus current counts by exact status at snapshot time. Include drill-down filters and snapshot so chart totals can be reproduced on the board. |
| GET /commander and /config | Current projects, currently working Task count, seven daily Done buckets and seven-day total. Publish validated dispatch concurrency with scope, effective revision and apply behavior. |

### Database and other state

- Keep the project’s Project Manager reference and each Task’s immutable role assignments. Preserve historical display IDs/names and node at assignment for each role. When existing data cannot establish a host, return unknown. Index project/name, participant/role/node and Task ID. Match combined filters on one assignment and deduplicate Tasks before counting.
- Keep append-only Task history unique by Task and sequence with event timestamp and actor/role. Retain payloads, ordered attachment references, submission and test-result links, correction links, replacement/related IDs, saved phase, stop request/confirmation and cutoff. Reconstruct the selected revision through its last included event.
- Maintain a current Task projection and history watermark atomically with new entries. Index project/status/updated time/ID plus terminal event time for cohort drill-down. Calculate median on individual elapsed durations for Tasks reaching Done in the selected window. Use UTC zero-filled days with an empty median represented by null. Snapshot lane totals, pages and reports against the same committed facts. Keep Formation settings separate from Task history.
