-- Immutable originals and attachment-name projection

CREATE TABLE file_store.availability (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO file_store.availability (id, code) VALUES
    (1, 'available'),
    (2, 'unavailable');


CREATE TABLE file_store.stored_file (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    hash text NOT NULL UNIQUE CHECK (hash ~ '^[0-9a-f]{64}$'),
    algorithm text NOT NULL DEFAULT 'sha256' CHECK (algorithm = 'sha256'),
    bytes bigint NOT NULL CHECK (bytes >= 0),
    media_type text NOT NULL,
    backend_locator text NOT NULL,
    availability_id smallint NOT NULL REFERENCES file_store.availability (id) ON DELETE RESTRICT,
    first_stored_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX stored_file_time_idx ON file_store.stored_file (first_stored_at, hash);


CREATE INDEX stored_file_size_idx ON file_store.stored_file (bytes, hash);


CREATE TABLE file_store.attachment_alias (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    stored_file_id uuid NOT NULL REFERENCES file_store.stored_file (id) ON DELETE RESTRICT,
    source_owner text NOT NULL CHECK (source_owner IN ('hangar', 'formation')),
    source_reference_id uuid NOT NULL,
    filename text NOT NULL CHECK (length(filename) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_owner, source_reference_id)
);


CREATE INDEX attachment_alias_file_idx
    ON file_store.attachment_alias (stored_file_id, filename);


CREATE INDEX attachment_alias_name_idx ON file_store.attachment_alias (lower(filename));


INSERT INTO file_store.schema_revision (revision) VALUES (2);
