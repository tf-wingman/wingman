-- Lifetime Conversation records preserve exact prepared inputs and turn outcomes

CREATE TABLE hangar.conversation_entry_kind (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.conversation_entry_kind (id, code) VALUES
    (1, 'input'), (2, 'result'), (3, 'question'), (4, 'answer'),
    (5, 'timeout'), (6, 'safety_error'), (7, 'error');


CREATE TABLE hangar.conversation_actor_kind (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.conversation_actor_kind (id, code) VALUES
    (1, 'commander'), (2, 'agent'), (3, 'system');


CREATE TABLE hangar.conversation (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL UNIQUE REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    latest_sequence bigint NOT NULL DEFAULT 0 CHECK (latest_sequence >= 0),
    latest_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((latest_sequence = 0) = (latest_at IS NULL))
);


CREATE INDEX conversation_latest_idx ON hangar.conversation (latest_at DESC NULLS LAST, id);


CREATE TABLE hangar.conversation_entry (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_id uuid NOT NULL REFERENCES hangar.conversation (id) ON DELETE RESTRICT,
    sequence bigint NOT NULL CHECK (sequence > 0),
    kind_id smallint NOT NULL REFERENCES hangar.conversation_entry_kind (id) ON DELETE RESTRICT,
    actor_kind_id smallint NOT NULL REFERENCES hangar.conversation_actor_kind (id) ON DELETE RESTRICT,
    actor_agent_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    text text NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    source_message_id uuid,
    dispatch_id uuid,
    task_id uuid,
    source_task_entry_id uuid,
    provider_turn_ref text,
    search_text tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conversation_id, sequence),
    CHECK ((actor_kind_id = 2) = (actor_agent_id IS NOT NULL)),
    CHECK (source_task_entry_id IS NULL OR task_id IS NOT NULL)
);


CREATE INDEX conversation_entry_task_idx ON hangar.conversation_entry (task_id, conversation_id, sequence);


CREATE INDEX conversation_entry_kind_time_idx ON hangar.conversation_entry (kind_id, at, conversation_id);


CREATE INDEX conversation_entry_search_idx ON hangar.conversation_entry USING gin (search_text);


CREATE UNIQUE INDEX conversation_entry_dispatch_input_idx
    ON hangar.conversation_entry (dispatch_id) WHERE kind_id = 1 AND dispatch_id IS NOT NULL;


CREATE TRIGGER conversation_entry_immutable
    BEFORE UPDATE OR DELETE ON hangar.conversation_entry
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.file_in_conversation_entry (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_entry_id uuid NOT NULL REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    hash text NOT NULL REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 1024),
    position integer NOT NULL CHECK (position >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conversation_entry_id, position)
);


CREATE INDEX file_in_conversation_entry_hash_idx ON hangar.file_in_conversation_entry (hash);


CREATE TRIGGER file_in_conversation_entry_immutable
    BEFORE UPDATE OR DELETE ON hangar.file_in_conversation_entry
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.conversation_entry_in_task_entry (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_entry_id uuid NOT NULL UNIQUE
        REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    task_id uuid NOT NULL,
    task_entry_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX conversation_entry_in_task_entry_task_idx
    ON hangar.conversation_entry_in_task_entry (task_id, task_entry_id);


CREATE TRIGGER conversation_entry_in_task_entry_immutable
    BEFORE UPDATE OR DELETE ON hangar.conversation_entry_in_task_entry
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (11);
