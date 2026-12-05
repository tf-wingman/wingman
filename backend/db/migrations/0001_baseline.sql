-- hangar service infrastructure

CREATE SCHEMA hangar;


CREATE TABLE hangar.schema_revision (
    revision integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);


INSERT INTO hangar.schema_revision (revision) VALUES (1);


CREATE TABLE hangar.config_target (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE hangar.config_setting (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES hangar.config_target (id) ON DELETE CASCADE,
    key text NOT NULL,
    effective jsonb NOT NULL,
    desired jsonb NOT NULL,
    pending_restart boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, key)
);


CREATE TABLE hangar.config_change (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES hangar.config_target (id) ON DELETE RESTRICT,
    revision bigint NOT NULL,
    actor jsonb NOT NULL,
    changes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, revision)
);


CREATE TABLE hangar.operation_receipt (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    actor_key text NOT NULL,
    operation text NOT NULL,
    idempotency_key text NOT NULL,
    fingerprint text NOT NULL,
    response_status smallint,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (actor_key, operation, idempotency_key),
    CHECK ((response_status IS NULL) = (response_body IS NULL))
);


CREATE TABLE hangar.read_snapshot (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    query_hash text NOT NULL,
    as_of timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    rows jsonb NOT NULL,
    context jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (expires_at > as_of)
);


CREATE INDEX read_snapshot_expiry_idx ON hangar.read_snapshot (expires_at);



-- formation service infrastructure

CREATE SCHEMA formation;


CREATE TABLE formation.schema_revision (
    revision integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);


INSERT INTO formation.schema_revision (revision) VALUES (1);


CREATE TABLE formation.config_target (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE formation.config_setting (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES formation.config_target (id) ON DELETE CASCADE,
    key text NOT NULL,
    effective jsonb NOT NULL,
    desired jsonb NOT NULL,
    pending_restart boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, key)
);


CREATE TABLE formation.config_change (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES formation.config_target (id) ON DELETE RESTRICT,
    revision bigint NOT NULL,
    actor jsonb NOT NULL,
    changes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, revision)
);


CREATE TABLE formation.operation_receipt (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    actor_key text NOT NULL,
    operation text NOT NULL,
    idempotency_key text NOT NULL,
    fingerprint text NOT NULL,
    response_status smallint,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (actor_key, operation, idempotency_key),
    CHECK ((response_status IS NULL) = (response_body IS NULL))
);


CREATE TABLE formation.read_snapshot (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    query_hash text NOT NULL,
    as_of timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    rows jsonb NOT NULL,
    context jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (expires_at > as_of)
);


CREATE INDEX read_snapshot_expiry_idx ON formation.read_snapshot (expires_at);



-- file_store service infrastructure

CREATE SCHEMA file_store;


CREATE TABLE file_store.schema_revision (
    revision integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);


INSERT INTO file_store.schema_revision (revision) VALUES (1);


CREATE TABLE file_store.config_target (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE file_store.config_setting (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES file_store.config_target (id) ON DELETE CASCADE,
    key text NOT NULL,
    effective jsonb NOT NULL,
    desired jsonb NOT NULL,
    pending_restart boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, key)
);


CREATE TABLE file_store.config_change (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES file_store.config_target (id) ON DELETE RESTRICT,
    revision bigint NOT NULL,
    actor jsonb NOT NULL,
    changes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, revision)
);


CREATE TABLE file_store.operation_receipt (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    actor_key text NOT NULL,
    operation text NOT NULL,
    idempotency_key text NOT NULL,
    fingerprint text NOT NULL,
    response_status smallint,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (actor_key, operation, idempotency_key),
    CHECK ((response_status IS NULL) = (response_body IS NULL))
);


CREATE TABLE file_store.read_snapshot (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    query_hash text NOT NULL,
    as_of timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    rows jsonb NOT NULL,
    context jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (expires_at > as_of)
);


CREATE INDEX read_snapshot_expiry_idx ON file_store.read_snapshot (expires_at);
