-- Original Commander messages remain separate from prepared coding-tool prompts

CREATE TABLE hangar.chat_platform (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.chat_platform (id, code) VALUES (1, 'telegram'), (2, 'discord');


CREATE TABLE hangar.chat_account (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    platform_id smallint NOT NULL REFERENCES hangar.chat_platform (id) ON DELETE RESTRICT,
    external_account_id text NOT NULL CHECK (length(external_account_id) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (platform_id, external_account_id),
    UNIQUE (instance_id, platform_id),
    UNIQUE (id, instance_id)
);


CREATE TRIGGER chat_account_immutable BEFORE UPDATE OR DELETE ON hangar.chat_account
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.chat_inbox (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL UNIQUE REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    latest_sequence bigint NOT NULL DEFAULT 0 CHECK (latest_sequence >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE hangar.inbound_message (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL,
    account_id uuid NOT NULL,
    platform_message_id text NOT NULL CHECK (length(platform_message_id) > 0),
    dm_id text NOT NULL CHECK (length(dm_id) > 0),
    sender_handle text NOT NULL,
    text text NOT NULL,
    arrival_sequence bigint NOT NULL CHECK (arrival_sequence > 0),
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (account_id, instance_id)
        REFERENCES hangar.chat_account (id, instance_id) ON DELETE RESTRICT,
    UNIQUE (account_id, platform_message_id),
    UNIQUE (instance_id, arrival_sequence)
);


CREATE INDEX inbound_message_latest_idx
    ON hangar.inbound_message (instance_id, arrival_sequence DESC);


CREATE TRIGGER inbound_message_immutable BEFORE UPDATE OR DELETE ON hangar.inbound_message
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.inbound_attachment (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    message_id uuid NOT NULL REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT,
    position integer NOT NULL CHECK (position >= 0),
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 1024),
    remote_id text NOT NULL CHECK (length(remote_id) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (message_id, position)
);


CREATE TRIGGER inbound_attachment_immutable BEFORE UPDATE OR DELETE ON hangar.inbound_attachment
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.file_in_inbound_attachment (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    inbound_attachment_id uuid NOT NULL UNIQUE
        REFERENCES hangar.inbound_attachment (id) ON DELETE RESTRICT,
    hash text NOT NULL REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX file_in_inbound_attachment_hash_idx ON hangar.file_in_inbound_attachment (hash);


CREATE TRIGGER file_in_inbound_attachment_immutable
    BEFORE UPDATE OR DELETE ON hangar.file_in_inbound_attachment
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.inbound_delivery_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.inbound_delivery_state (id, code) VALUES
    (1, 'pending'), (2, 'ready'), (3, 'accepted'), (4, 'stalled');


CREATE TABLE hangar.inbound_delivery (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    message_id uuid NOT NULL UNIQUE REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT,
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.inbound_delivery_state (id) ON DELETE RESTRICT,
    prepared_entry_id uuid UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((state_id = 3) = (prepared_entry_id IS NOT NULL))
);


CREATE INDEX inbound_delivery_pending_idx ON hangar.inbound_delivery (created_at, id)
    WHERE state_id <> 3;


ALTER TABLE hangar.conversation_entry ADD CONSTRAINT conversation_source_message_fk
    FOREIGN KEY (source_message_id) REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT;


CREATE OR REPLACE VIEW hangar.attachment_reference AS
    SELECT id, hash, filename FROM hangar.file_in_conversation_entry
    UNION ALL
    SELECT f.id, f.hash, a.filename FROM hangar.file_in_inbound_attachment f
        JOIN hangar.inbound_attachment a ON a.id = f.inbound_attachment_id;


INSERT INTO hangar.schema_revision (revision) VALUES (23);
