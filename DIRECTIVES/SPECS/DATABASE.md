# Database

Hangar, Formation, and File Store share one PostgreSQL database per Project Wingman
deployment. Each service owns its tables in one or more PostgreSQL schemas.
Use the service name for a schema covering the whole service, or
`<service>_<domain>` when the service has distinct business domains.

| Service | Data it owns | Example schema names |
| --- | --- | --- |
| Hangar | Agent instances, Conversations, and cluster-wide Shared Memory | `hangar`, or schemas such as `hangar_agents`, `hangar_conversations`, and `hangar_memory` |
| Formation | Projects, document libraries, Tasks, task history, and dispatch | `formation`, or schemas such as `formation_projects` and `formation_tasks` |
| File Store | Content hash, storage location, size, and availability of each stored file | `file_store` |

## Conversation and Shared Memory

PostgreSQL holds the original Conversation records and Shared Memory entries.
Hangar retrieves Conversation entries in order by Agent Instance or directly
through their linked Task entries. For Shared Memory, use exact dictionary
lookup, scope filters, and PostgreSQL full-text search. Full-text search can
also find earlier Conversation entries by keyword.

If keyword search regularly misses relevant memories expressed in different
words, use pgvector in the same database as the first option for semantic
search over selected Shared Memory entries. Evaluate Mem0 if Wingman needs
its bundled extraction, deduplication, and retrieval. Wingman owns the
rules for eligible sources, scope, and corrections.

Consider Milvus if measured search load warrants scaling vector retrieval
independently. In that case, Milvus holds a derived search index and
PostgreSQL holds the original records.

## Cross-service access

Each service exposes an API for the operations it supports on its own data.
Other services may read across schemas and maintain relationships between
records in different schemas. For creates, updates, and deletes of another
service's primary records, use the owning service's API. A direct database
write to those records is a last resort when no viable alternative exists.

## Data conventions

1. **Business domains.** Within the shared PostgreSQL database, each service uses a service-wide schema or a schema for each of its business domains. Table names are singular and use `snake_case`. A foreign key column names the entity or role it references, such as `project_id` or `assignee_id`.

2. **Row identity.** Domain records have native `uuid` primary keys with UUIDv7 defaults. Existing UUIDs survive import. External identifiers are separate from internal identity and unique within their source.

3. **Lifecycle and time.** `created_at` records insertion. On mutable rows, `updated_at` records the last change. On soft-deletable rows, `deleted_at` records deletion and is null while active. Mutable, soft-deletable tables have all three. Instants use `timestamptz`. Business events have their own timestamps, such as `observed_at` or `paid_at`.

4. **Entities and relationships.** Each entity type has its own table. An `x_in_y` table represents the relationship between `x` and `y`, with foreign keys to both. Role, order, and effective dates belong to the relationship row. Its uniqueness constraint reflects whether the same pair can occur more than once. Taxonomy and workflow state have separate representations.

5. **Shared vocabulary.** Use a `smallint` primary key and a unique, stable `code` for small, product-owned lookup tables. Foreign keys to these tables use `smallint`. `smallserial` is acceptable as the primary-key declaration because its underlying column type is `smallint`.

   Assign each ID explicitly in seed SQL and in every migration that adds a lookup value. Each ID–code pair has the same meaning in every installation. Retired IDs remain reserved. When a table uses `smallserial`, inserts still supply the ID explicitly, so the sequence can remain unused. Enums and checked values are reserved for small, closed sets.

6. **Relational integrity.** PostgreSQL enforces invariants through `NOT NULL`, `CHECK`, `UNIQUE`, and explicit foreign keys. A constraint can span several columns when their values depend on one another. Foreign keys use `CASCADE` for dependent rows, `RESTRICT` for protected references, and `SET NULL` for optional links whose rows survive deletion.

7. **Uniqueness and indexing.** Each business key has a defined scope, such as the entire database, an owner, or a source. Its uniqueness may span all history or only active rows. Composite, partial, and expression indexes enforce these distinctions. Read indexes reflect actual filters, joins, and sort order.

   Formation enforces one Task ID per worker instance across all roles, projects, and history, including closed Tasks. Several worker roles on that Task may reference the same instance. Creator attribution is independent of this constraint. [Lifetime worker assignment](FORMATION_TASK.md#lifetime-worker-assignment)

8. **Facts and payloads.** Core facts have typed columns. Variable payloads use `jsonb`, with validation for fields the application relies on. Public inputs, provider-native payloads, and internal execution details remain distinct.

9. **History and lineage.** Snapshots preserve accepted inputs. Derived records identify their sources, and corrections identify who or what supplied them. Current state is distinct from append-only events and ledgers.

   Formation's Task history is append-only. Corrections append entries and identify what they supersede. The current Task state reflects that history. [Formation task history](FORMATION_TASK.md)

10. **Quantities and units.** Monetary amounts use integer minor units with an explicit currency. Fractional balances use fixed-precision `numeric` with an explicit unit or scale.

11. **File identity and storage.** File Store keeps immutable objects on disk or in S3. Each attachment retains its original filename and references the stored object by content hash. PostgreSQL records each file’s identity, location, checksum, size, and lifecycle. Original availability and derivative readiness are independent states. [File Storage spec](FILE_STORE_STORAGE.md)

12. **Transactions and retries.** Related state changes commit atomically. An idempotency key identifies one request within the scope of an actor and operation. Retrying with the same key and contents preserves the original effect. Reusing the key with different request contents is invalid. Conditional claims or expiring leases govern ownership when workers compete for the same work.

## Schema evolution

13. **Canonical schema.** `backend/db/wingman.sql` is the source of truth for the current database schema. It defines the complete schema at the latest revision through creation statements, inline constraints, and lookup seeds. It stands on its own in an empty database.

14. **Immutable baseline.** The initial migration executes its own frozen SQL snapshot, including lookup seeds. The snapshot preserves the first revision independently of the canonical DDL and current application models.

15. **Schema evolution.** Each change to a released schema has an ordered migration from the preceding revision. The canonical DDL and application mappings describe the resulting state. Released revisions remain immutable.

16. **Schema equivalence.** A fresh installation from the canonical DDL and a database migrated from the baseline to the same revision have identical application schema objects, constraints, indexes, and required lookup seeds.

## SQL style guide

1. Each SQL block ends on its own line.
2. Two empty lines follow a closing `);` before the next statement or comment, including a related index or seed insert.
3. Three empty lines separate business domains.
4. A domain heading has one empty line beneath it.
5. A comment describing a specific object sits directly above its definition.
