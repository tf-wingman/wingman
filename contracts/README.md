# Wingman Tasks consumer contract

`tasks-api-v1.openapi.json` pins the API v1 schema published by Wingman Tasks at
the repair/research role extension. Upstream: https://github.com/adjutant/wingman-tasks
The schema is copied into this project deliberately; tests and deployment never
read a sibling checkout or import the Tasks Python package.

`backend/tests/test_task_contract.py` validates the client's generated requests
and representative responses against this artifact. Compatible server additions
do not require simultaneous Wingman releases. Review a newly published schema
before updating this copy. Breaking API versions require an explicit client
upgrade and tests, rather than a source-layout dependency.

The runtime negotiates `Wingman-Tasks-API: 1`, rejects missing/incompatible response
versions, and checks `/health` before each mutation, including file uploads. An
unversioned older server cannot receive a write through this client. Tasks
availability/compatibility errors remain visible in node health; canonical task
work cannot proceed until the configured service is compatible.
