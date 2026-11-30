# Wingman Tasks consumer contract

`tasks-api-v2.openapi.json` pins the API v2 schema published by Wingman Tasks at
the general-purpose seven-role lineup. Upstream: https://github.com/adjutant/wingman-tasks
The schema is copied into this project deliberately; tests and deployment never
read a sibling checkout or import the Tasks Python package.

`backend/tests/test_task_contract.py` validates the client's generated requests
and representative responses against this artifact. Compatible server additions
do not require simultaneous Wingman releases. Review a newly published schema
before updating this copy. Breaking API versions require an explicit client
upgrade and tests, rather than a source-layout dependency.

The runtime negotiates `Wingman-Tasks-API: 2`, rejects missing/incompatible response
versions, and checks `/health` before each mutation, including file uploads. An
unversioned older server cannot receive a write through this client. Tasks
availability/compatibility errors remain visible in node health; canonical task
work cannot proceed until the configured service is compatible.

API v2 requires a coordinated Formation/client upgrade. The v1 schema is retained
as historical documentation. On upgrade, Formation pauses affected unfinished
legacy assignments for human inspection and reassignment. Local direct Worker
threads retain their existing ownership, runtime IDs, policies and directories.
