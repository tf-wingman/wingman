# Implementation plans

## Backend

Start with the [backend package layout and delivery sequence](BACKEND.md). The [common API design](BACKEND_API.md) defines the HTTP conventions and payloads used by all six clients. The [Formation–Hangar protocol](BACKEND_DISPATCH.md) defines registration, push delivery, acknowledgements, stop control and recovery across nodes.

| Service | Backend implementation and API design |
| --- | --- |
| Hangar | [Node membership, agent runtime, Conversation and Shared Memory](HANGAR_BACKEND.md) |
| Formation | [Projects, libraries, Task lifecycle, board and reports](FORMATION_BACKEND.md) |
| File Store | [Immutable upload, catalog, preview and download](FILE_STORE_BACKEND.md) |

## Clients

Each row has two independently deliverable clients. Start with the web journeys and use the same service contract and fixtures for the terminal work. There is no fleet-wide release gate.

| Service | TypeScript + React | Rust terminal client |
| --- | --- | --- |
| Hangar | [Web implementation](HANGAR_WEB.md) | [CLI implementation](HANGAR_CLI.md) |
| File Store | [Web implementation](FILE_STORE_WEB.md) | [CLI implementation](FILE_STORE_CLI.md) |
| Formation | [Web implementation](FORMATION_WEB.md) | [CLI implementation](FORMATION_CLI.md) |

The [Wingman Coding client plan](CODING_CLIENTS.md) covers a fleet-wide coding workspace for web, native Linux desktop and native Linux terminal, with a common feature set and six themes.

The [Coding client layout plan](CODING_CLIENTS_LAYOUT.md) sets the current CLI session and graphical Inbox targets and includes captures of the installed OpenCode references.

### Client sequencing

1. For the chosen service, agree its slice of the [backend requests](../NOTES/BE_4_FE.md) and capture representative success, empty, stale, conflict and error responses. Use these fixtures to develop the clients while the service owner implements its schema changes and API.
2. Build the [web shell](../FE_SPECS/INDEX.md) alongside the first usable service view. Share tested primitives with the next webapp. Ship a static bundle per service with runtime URL configuration. Deliver the service's Config and Commander routes in the same release.
3. Build the [terminal shell](../CLI_SPECS/INDEX.md) with the first terminal client. Package the shared crate into each binary. Reuse wire examples and semantic colors. Keep independent entry points, navigation, dependencies and release artifacts.
4. Exercise each client first with fixtures and then against its actual service. A fixture-only run leaves integration pending. Test its public URL or installed binary from a different node, with the other webapps shut down. Verify the visible endpoint, cluster CA, version check and a real read. Test a reversible config change on an isolated service and read back the effective revision.

### Client acceptance evidence

- **Web** — Capture the landing view, form and detail overlay across all six themes. At narrow and wide widths, verify keyboard-only use, dialog focus, reduced motion, contrast, Back/refresh on a deep link, stale refresh and recovery. Serve the bundle under a path prefix with a separate API origin. Record the service version and tested URLs.
- **Terminal** — Exercise keyboard and mouse separately, inside tmux and in a regular terminal. Cover resize, input during a delayed read, loss/recovery of the connection, clean shell restoration and six theme choices at reduced color depth. Record p95 local input-to-paint, idle repaint count and the cache bound under the workload in the terminal spec.
- **Contract** — Confirm IDs, revision conflicts, timestamps, pagination, units and unavailable data survive a round trip. For read-only surfaces, inspect the commands and network trace while navigating. Only documented service mutations and explicit Config changes may write.
