-- Chat cursors and delivery evidence survive process restarts

CREATE TABLE hangar.chat_account_state (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    account_id uuid NOT NULL UNIQUE REFERENCES hangar.chat_account (id) ON DELETE RESTRICT,
    cursor bigint CHECK (cursor >= 0),
    state text NOT NULL DEFAULT 'connecting' CHECK (state IN ('connecting', 'online', 'offline', 'error')),
    error_code text,
    observed_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


ALTER TABLE hangar.inbound_delivery
    ADD COLUMN last_attempt_at timestamptz,
    ADD COLUMN retry_at timestamptz,
    ADD COLUMN attempt_count bigint NOT NULL DEFAULT 0 CHECK (attempt_count >= 0);


CREATE TABLE hangar.chat_send_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.chat_send_state (id, code) VALUES
    (1, 'pending'), (2, 'sending'), (3, 'delivered'), (4, 'uncertain'), (5, 'rejected');


CREATE TABLE hangar.outgoing_message (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    conversation_entry_id uuid NOT NULL UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    source_message_id uuid REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT,
    state_id smallint NOT NULL DEFAULT 1 REFERENCES hangar.chat_send_state (id) ON DELETE RESTRICT,
    account_id uuid REFERENCES hangar.chat_account (id) ON DELETE RESTRICT,
    dm_id text,
    selected_at timestamptz,
    delivered_at timestamptz,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((account_id IS NULL) = (dm_id IS NULL)),
    CHECK ((account_id IS NULL) = (selected_at IS NULL)),
    CHECK ((state_id = 3) = (delivered_at IS NOT NULL)),
    CHECK (dm_id IS NULL OR length(dm_id) > 0)
);


CREATE INDEX outgoing_message_pending_idx ON hangar.outgoing_message (instance_id, created_at, id)
    WHERE state_id IN (1, 2, 4);


CREATE FUNCTION hangar.preserve_outgoing_message() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NOT EXISTS (
            SELECT 1 FROM hangar.conversation_entry e
            JOIN hangar.conversation c ON c.id = e.conversation_id
            JOIN hangar.agent_instance a ON a.id = c.instance_id
            WHERE e.id = NEW.conversation_entry_id AND a.id = NEW.instance_id
                AND a.base_group_id IN (1, 2)
                AND e.source_message_id IS NOT DISTINCT FROM NEW.source_message_id
        ) THEN
            RAISE EXCEPTION 'A chat reply belongs to its user-facing instance and original source'
                USING ERRCODE = '23514';
        END IF;
    ELSE
        IF ROW(NEW.id, NEW.instance_id, NEW.conversation_entry_id, NEW.source_message_id, NEW.created_at)
           IS DISTINCT FROM ROW(OLD.id, OLD.instance_id, OLD.conversation_entry_id, OLD.source_message_id, OLD.created_at)
           OR (OLD.selected_at IS NOT NULL AND ROW(NEW.account_id, NEW.dm_id, NEW.selected_at)
               IS DISTINCT FROM ROW(OLD.account_id, OLD.dm_id, OLD.selected_at))
           OR (OLD.state_id IN (3, 5) AND NEW.state_id <> OLD.state_id)
           OR (OLD.state_id = 4 AND NEW.state_id IN (1, 2)) THEN
            RAISE EXCEPTION 'Chat source, selected destination and final delivery evidence are immutable'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER outgoing_message_identity BEFORE INSERT OR UPDATE ON hangar.outgoing_message
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_outgoing_message();


CREATE TRIGGER outgoing_message_no_delete BEFORE DELETE ON hangar.outgoing_message
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.outgoing_part (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    message_id uuid NOT NULL REFERENCES hangar.outgoing_message (id) ON DELETE RESTRICT,
    position integer NOT NULL CHECK (position >= 0),
    kind text NOT NULL CHECK (kind IN ('text', 'file')),
    text text,
    hash text REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    filename text,
    state_id smallint NOT NULL DEFAULT 1 REFERENCES hangar.chat_send_state (id) ON DELETE RESTRICT,
    first_attempt_at timestamptz,
    last_attempt_at timestamptz,
    attempt_count bigint NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    retry_at timestamptz,
    external_message_id text,
    error_code text,
    delivered_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (message_id, position),
    CHECK (CASE kind WHEN 'text' THEN text IS NOT NULL AND length(text) > 0 AND hash IS NULL AND filename IS NULL
        ELSE text IS NULL AND hash IS NOT NULL AND filename IS NOT NULL AND length(filename) BETWEEN 1 AND 1024 END),
    CHECK ((state_id = 3) = (external_message_id IS NOT NULL)),
    CHECK ((state_id = 3) = (delivered_at IS NOT NULL)),
    CHECK (last_attempt_at IS NULL OR first_attempt_at IS NOT NULL)
);


CREATE INDEX outgoing_part_pending_idx ON hangar.outgoing_part (retry_at, message_id, position)
    WHERE state_id = 1;


CREATE FUNCTION hangar.preserve_outgoing_part() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.message_id, NEW.position, NEW.kind, NEW.text, NEW.hash, NEW.filename, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.message_id, OLD.position, OLD.kind, OLD.text, OLD.hash, OLD.filename, OLD.created_at)
       OR (OLD.first_attempt_at IS NOT NULL AND NEW.first_attempt_at IS DISTINCT FROM OLD.first_attempt_at)
       OR (OLD.state_id IN (3, 5) AND NEW.state_id <> OLD.state_id)
           OR (OLD.state_id = 4 AND NEW.state_id IN (1, 2))
       OR (OLD.state_id = 3 AND ROW(NEW.external_message_id, NEW.delivered_at)
           IS DISTINCT FROM ROW(OLD.external_message_id, OLD.delivered_at)) THEN
        RAISE EXCEPTION 'Chat message parts and final receipts are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER outgoing_part_immutable BEFORE UPDATE ON hangar.outgoing_part
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_outgoing_part();


CREATE TRIGGER outgoing_part_no_delete BEFORE DELETE ON hangar.outgoing_part
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (25);
