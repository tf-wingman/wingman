# Database

Wingman, Formation, and Files share one PostgreSQL database per Project Wingman
deployment. Each service owns its tables in one or more PostgreSQL schemas.
Use the service name for a schema covering the whole service, or
`<service>_<domain>` when the service has distinct business domains.

| Service | Data it owns | Example schema names |
| --- | --- | --- |
| Wingman | Agent instances, Conversations, and cluster-wide Hive Memory | `wingman`, or schemas such as `wingman_agents`, `wingman_conversations`, and `wingman_memory` |
| Formation | Projects, document libraries, Tasks, task history, and dispatch | `formation`, or schemas such as `formation_projects` and `formation_tasks` |
| Files | Content hash, storage location, size, and availability of each stored file | `files` |

File bytes live on disk or in S3. Each attachment retains its original filename
and refers to the stored bytes by content hash. [Files](FILES.md#file-storage)

## Data conventions

- Use singular `snake_case` table names. Give domain records native `uuid`
  primary keys with UUIDv7 defaults. Preserve IDs on import and keep external
  identifiers unique within their source.
- Name foreign keys for the entity or role they reference, such as `project_id`
  or `assignee_id`. Use `x_in_y` tables for relationships that carry their own
  attributes, such as order or effective dates.
- Use `timestamptz` for instants. Record insertion in `created_at`, changes to
  mutable rows in `updated_at`, and soft deletion in `deleted_at` where supported.
  Give business events their own timestamps.
- Enforce required values, references, and uniqueness with PostgreSQL constraints.
  Scope each business key to the domain where it is unique. Index the filters,
  joins, and ordering used to read the data.
- Give small product-owned lookup tables explicit `smallint` IDs and stable,
  unique codes. Seed the same ID–code pairs in every installation and reserve
  retired IDs.
- Store core facts in typed columns. Use `jsonb` for variable payloads and
  validate the fields the service relies on. Preserve accepted inputs and link
  derived records and corrections to their sources.
- Commit related changes atomically. Scope idempotency keys to the actor and
  operation. A retry with the same key and contents preserves the original
  effect. Reject reuse of the key with different contents.

Formation's Task history is append-only. Corrections append entries and identify
what they supersede. The current Task state reflects that history.
[Formation task history](FORMATION.md#formation-task-history)

## Schema evolution

Keep the canonical DDL for all service schemas in `backend/db/wingman.sql`.
It defines the current tables, constraints, indexes, and required lookup seeds
for a fresh database. The initial migration uses its own frozen baseline. Each
subsequent revision adds an ordered migration and updates the canonical DDL.
Released migrations are immutable. A fresh install and a migrated database at
the same revision must have equivalent schema objects and required seed data.
