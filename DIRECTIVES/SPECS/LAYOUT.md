# Independent project and component boundaries

This repository is one project with its own component manifests, source,
tests, documentation, deployment tooling, CI and releases. It may grow into a
larger monorepo. Do not place another project's components under its manifest
or make builds depend on a sibling checkout or parent workspace manager.

- `backend/`: installable Python `src/` package, uv environment/lockfile and tests.
- `frontend/`: browser source, native Node build/check/tests and npm lockfile.
- `config/examples/`: generic explicit deployment configurations.
- `scripts/`: this project's own deployment and verification tools.
- `contracts/`: versioned HTTP boundary artifacts.
- `DIRECTIVES/SPECS/` and `DIRECTIVES/RUNBOOKS/`: durable decisions and operations.
- `storage/`: entirely ignored local databases, managed files, temporary files and logs.

Only create additional components such as mobile, WASM or a website when this
project needs them. Each component owns its language toolchain and dependencies.
uv prepares Python environments/build artifacts. Python runs the backend and
runtime subprocesses directly. Node builds browser assets at deployment time.
The backend serves only the explicitly configured frontend build path.

The user chooses the checkout and configuration locations. Every runtime path
is configured, and relative paths resolve from the configuration file. Missing,
unreadable, incomplete or invalid configuration prevents startup before runtime
storage is created. No automatic remote checkout, central fleet launcher or
implicit storage/workspace location is required. Authentication remains deferred.

Wingman owns its node journal, conversations, elections and local agent runtime.
Its configured project workspace contains only project directories, one per
project. Project specifications, notes, dependencies, builds and runtime products
stay inside that project's repository. Wingman and node state belong outside that
workspace, in explicitly configured node-owned storage. Excluded paths and
symlink boundaries apply to agent file access.

Every federating node has the required network configuration file. Membership
changes require restart. Wingman consumes Tasks over its versioned HTTP contract;
it never imports Tasks source or holds a second canonical task database.
Shared records and managed attachments go through Tasks APIs. Local node state
is not a replacement for canonical tasks or acceptance evidence.
