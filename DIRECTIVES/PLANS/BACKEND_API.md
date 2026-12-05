# Common backend API design

Each service exposes its own HTTPS base, usually `/api/v1`. Routes in these plans are relative to that base. The designs below supply implementation contracts for [BE_4_FE](../NOTES/BE_4_FE.md). The service-specific plans add their own request and response fields. Publish separate OpenAPI documents and validate successful and unsuccessful examples against the actual FastAPI routes. Use strict request models. Document nullable fields, required keys, enums, formats and bounds in the generated schemas.

## Wire conventions

| Shape | Fields and meaning |
| --- | --- |
| ID, time, range | IDs are UUID strings except content hashes and declared lookup codes. Use RFC 3339 UTC instants, UTC calendar dates for daily buckets, inclusive lower and exclusive upper bounds. |
| Reference | `{id,label}`. Preserve the ID and return a null label if it cannot be resolved. Catalog definitions can also carry their bound revision. |
| Actor | `{"kind":"commander"}`, `{"kind":"agent","id":…}` or server-generated `{"kind":"system"}`. The Commander is the sole human. Attribution and checks on workflow roles apply independently of login. Serve these APIs without authentication. |
| Attachment | `{hash,filename}` in original order. All wire hashes use the same algorithm and encoding as the File Store plan. Preserve the filename here, including when identical bytes were attached elsewhere under another name. |
| List | `{items,next_cursor,as_of,snapshot}`. Accept `limit` (default 50, range 1–100), `cursor` and declared filters. Return null at the end, 200 and an empty array for no matches. Sort ties by stable ID, or by hash for file lists. |
| Conditional reads | Return `ETag` on resource and view GETs. An unchanged representation with matching `If-None-Match` returns 304 with no body. Include all filters, derived observations and relevant revisions when computing the tag. |
| Writes | Send `Idempotency-Key` on commands and `If-Match` for revision-checked mutations. Identify actor and target from the envelope, resource path and scope. For Commander-only DELETE use the implicit sole Commander and record it server-side. Successful creates return 201, ordinary reads/commands 200, durable pending operations 202 plus their ID and state. |
| Error | `{code,message,fields:[{path,reason}],blockers:[{kind,id,label}],current_revision?,retryable}`. Use 404 for unknown ID, 409 for state/usage or changed-body key reuse, 412 for stale revision, 422 for invalid fields/filter combinations, 503 for unreachable target. Use 410 with `cursor_expired` to restart a paged read. |

Store an operation receipt keyed by actor, service, operation and idempotency key. Fingerprint the target, normalized request and original precondition. Check for an existing receipt before evaluating current preconditions. Atomically commit owner data and the outcome. Concurrent copies serialize on the unique key. For external work persist the pending operation before the side effect, then reconcile the same operation ID. A repeated request returns its recorded result or current pending state. Enforce replay semantics also for DELETE after retirement.

For paging, a timestamp alone cannot freeze mutable rows across requests. First implement short-lived server-side read snapshots. In one repeatable-read transaction capture the ordered matching row versions or projected values required by that view, plus counts. Return an opaque snapshot ID and cursor bound to its query, order and last key. Bound storage with expiry and cleanup. Immutable histories can pin their maximum committed sequence and page by sequence. Formation board/report drill-downs share the same underlying Task snapshot so narrowing the filter remains reproducible. Reject a cursor applied to different filters. Preserve IDs and projected fields when a concurrent mutation moves or retires a row.

## Common routes

| Route | Request | Successful response |
| --- | --- | --- |
| `GET /meta` | None | `{service,deployment:{id,label},api_major,server_time,capabilities:[code],public_web_bases:{hangar,formation,file_store},node?,cluster?}`. Missing web bases are null. Hangar includes serving node and cluster refs. Use service codes `hangar`, `formation`, `file_store`. |
| `GET /config` | Hangar requires `node_id`. Other services target the local deployment. | `{target,revision,observed_at,settings:[Setting],drift?}` plus ETag. Target is `{service,id}` where ID identifies the node or deployment. For Hangar return handle mapping drift with observed and unknown nodes. |
| `PATCH /config` | `{actor,target,changes:{key:value}}`, key and revision headers | `{target,revision,results:[{key,state,effective,pending}],observed_at}`. State is applied or pending_restart. Return validation errors together and reject the whole invalid patch. |
| `GET /commander` | Service-local scope, default seven UTC days including today | `{commander:{label},deployment,as_of,metrics:[Metric],daily:[Bucket]}`. Metric carries `code,value,unit,state,observed_at,window_start,window_end,reporting_count,eligible_count,drill_down`. A bucket carries `date` and the corresponding metrics. Use null for inapplicable window, drill-down or coverage. |

A Setting publishes `key,label,type,unit,min,max,choices,default,effective,pending,mutable,restart_required`. Type drives the form control. A secret setting uses only its descriptive fields, `mutable:false` and `configured:boolean`. Keep secret values out of reads, patches, receipts, logs and revision history. Metric state is `measured`, `missing`, `partial` or `stale`. Report a measured zero as 0 and a missing measurement as null. Return coverage with partial token totals. Each service plan defines its metric codes.

Example config request with a fresh idempotency key and the ETag from GET:

```json
{
  "actor": {"kind": "commander"},
  "target": {"service": "formation", "id": "019535d9-3df7-79fb-b466-fa907fa17f9e"},
  "changes": {"dispatch_concurrency": 8}
}
```

Proposed implementation bounds are heartbeat interval 1–300 seconds, dispatch concurrency 1–256, and preview byte cap 1–1048576. Publish the deployment's actual defaults and constraints through GET. On Hangar, forward remote config reads/writes to the named node using its HTTPS interface. Record the intended nonsecret revision, then serialize file-backed edits at the target, atomically replace TOML and record effective or pending state. Preserve unrelated settings and locally managed secrets during replacement. On restart reconcile the desired revision with the value actually applied. After an ambiguous disconnect keep the observed state separate from the requested state and allow retry with the same key. Apply concurrency changes to admission of new turns.

Allow configured browser origins and OPTIONS preflight for route methods and `Content-Type`, `Idempotency-Key`, `If-Match`, `If-None-Match`. Expose ETag, response location and download headers needed by browsers. Test path prefixes, cross-origin reads, field errors, wrong-target edits, failed target contact, restart-pending settings, read-back, key replay after response loss and cursor expiration for both client types.
