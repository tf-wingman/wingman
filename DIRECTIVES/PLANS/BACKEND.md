# Backend implementation plan

Deliver three independently installable Python services in one uv workspace. Run one Hangar process per node, one Formation process with its dispatcher, and one File Store. Each includes its own FastAPI application, OpenAPI document, PostgreSQL connection pool and typed deployment configuration. A one-machine deployment uses these same entry points. The Commander’s browser and terminal each connect to the service they are inspecting.

## Package layout

```text
backend/
  pyproject.toml                 uv workspace membership, development tools
  uv.lock
  db/
    wingman.sql                  complete installable current DDL and seeds
    migrations/                 frozen baseline and ordered upgrades
  packages/
    wingman_wire/               shared public value types, protocol fixtures
  services/
    hangar/
      pyproject.toml
      src/hangar/
        app.py  settings.py
        agent_registry/  agent_harness/  coding_agent_connector/
        conversation/  chat_adapter/  shared_memory/
      tests/
    formation/
      pyproject.toml
      src/formation/
        app.py  settings.py
        project/  library/  task/  scheduling_and_dispatch/
      tests/
    file_store/
      pyproject.toml
      src/file_store/
        app.py  settings.py  file_storage/
      tests/
  tests/integration/            public API journeys across real processes
```

Use one package entry point per service. Organize a module around its operations. Keep HTTP routers and Pydantic request/response types at its boundary, business rules in ordinary Python, and parameterized SQL in the owning module. Use psycopg async pools, FastAPI lifespan to open and close resources, and a single ASGI worker for each stateful process initially. Run the Formation dispatcher as a supervised lifespan task with a durable database backlog. Give Hangar one socket supervisor, one delivery worker pool and one platform receiver per configured account. A worker failure must be observable through readiness and recovery. Release clients of other services as small typed adapters in the calling service. Only share protocol types that actually cross boundaries. Domain projections, repositories and connector credentials stay with their owners.

## Persistence and deployment

1. Start with schemas `hangar`, `formation` and `file_store` in one PostgreSQL database. Make each service role the writer of its own schema. Grant SELECT on named cross-service projections as needed. Route primary record changes through the owning API. Use the database identity, reference, index, timestamp, lookup seed, history and SQL formatting rules in [DATABASE.md](../SPECS/DATABASE.md).
2. Bootstrap database objects with a separate migration command and a migration lock. Give the initial migration its own frozen copy of the baseline. Update the canonical DDL with each subsequent revision. In CI install one empty database from the canonical file and a second through all migrations. Compare normalized schema dumps, constraints, functions, indexes and explicit lookup ID/code pairs. Test an upgrade with existing Task and Conversation history. Use a PostgreSQL installation supporting the UUIDv7 default, and preserve IDs on import.
3. Each service reads its own operator-managed TOML and external secret references. Configure endpoints, public web bases, allowed browser origins, TLS trust, PostgreSQL connection, and host assignments independently. Configure node identity and managed connector/chat accounts on Hangar, concurrency on Formation, and a disk directory or S3 backend on File Store. Keep service deployment directories separate from project workspaces. Check the configured path exists locally before invoking a project worker on that node.
4. Terminate TLS at the service listener or a deployment proxy. Preserve the configured path prefix, forward WebSocket upgrades to Formation and serve the API on HTTPS. Use the cluster trust chain. Runtime operations use HTTPS and one outbound WSS connection per Hangar node. SSH is for host administration and membership verification. Source records remain inspectable when another service's web client is unavailable.
5. Provide process liveness and service readiness separately. Report database/schema compatibility and critical local startup failures. A disconnected Hangar is an observed delivery condition in Formation. Log service, operation, IDs, timing, retry state and error category. Keep message text, raw credentials and file bytes out of routine diagnostics.

## Delivery order and proof of completion

| Increment | Implement | Acceptance evidence |
| --- | --- | --- |
| 1. Three service skeletons | Workspace, migration command, scoped pools, common HTTP contracts and config reconciliation. Export OpenAPI per service and JSON Schema for WebSocket frames. | Build and start each package alone. Connect remotely with a cluster CA and a path prefix. Test wrong service kind, incompatible major, CORS preflight, config retry and stale revision. |
| 2. Immutable attachments | File Store upload, existence check, retrieval, alias projection, preview and catalog. | Two callers race to store the same bytes. Later attach two names. Verify one object, both names, checksummed downloads and cleanup after interrupted upload. |
| 3. Agent hosting | Hangar registry, definitions, lifecycle of connector/thread, Conversation, node membership and registration. | Start Main and Secondary using the same package. Bind an idle Drone, restart its process, inspect its original thread and Conversation from the other node. |
| 4. One Direct Task | Formation project/library and atomic Task creation. Connect the dispatcher to Hangar. Run a real OpenCode turn, store its output and submit it back. | Follow one dispatch ID, Conversation input, output, and Formation entries from Created through Done. Reconnect between acceptance and start acknowledgement and reproduce the same logical effect. |
| 5. Tested Tasks and interruptions | Frozen handoffs, all role combinations, mid-turn delivery, follower notices, stop/resume, cancellation, replacement and confirmed thread loss. | Run Assignee, Tester and Fixer across nodes. Exercise two rounds, editing a workspace file after submission. Verify exactly which bytes and requirements each turn received. Inject failure at each durable boundary. |
| 6. Human inputs and reference material | Both DMs, project selection, library reads/writes, Shared Memory and remaining connector integrations. | Switch platforms mid-exchange, compare raw DM with prepared input, retrieve a cited document, inspect a tentative and then corrected dictionary entry. Verify each connector’s reported capabilities on its installed version. |
| 7. Remote inspection | Complete service-specific board, reports, catalogs, transcripts and Commander aggregates. Share fixtures with both clients as each endpoint lands. | Exercise actual remote web and CLI contracts at 10,000 records with pages of at most 100. Compare reports to board rows, metrics to recorded facts, history to selected revision, and stale/partial responses to injected outages. |

Ship compatible endpoint slices independently as soon as their fixtures and service integration checks pass. Keep a common test deployment with isolated workspaces, two Hangar nodes, a real PostgreSQL database, File Store, and a controllable connector for deterministic crash tests. Use the real coding tool for a separate smoke test. No test needs production accounts, personal messages or production files.

## Implementation references

- [Service boundaries and delivery](../SPECS/CODEBASE.md), [deployment scope](../SPECS/PROJECT.md), [client requirements](../NOTES/BE_4_FE.md).
- PostgreSQL UUID functions and transaction snapshots. https://www.postgresql.org/docs/current/functions-uuid.html and https://www.postgresql.org/docs/current/transaction-iso.html
- FastAPI WebSocket endpoints. https://fastapi.tiangolo.com/advanced/websockets/
