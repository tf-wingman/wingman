-- Native thread turns keep prompt identity, execution evidence and provider-reported usage

CREATE TABLE hangar.turn_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.turn_state (id, code) VALUES
    (1, 'pending'), (2, 'running'), (3, 'completed'), (4, 'uncertain'), (5, 'rejected');


CREATE TABLE hangar.thread_turn (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    request_id uuid NOT NULL UNIQUE,
    request_fingerprint text NOT NULL,
    instance_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    input_entry_id uuid NOT NULL UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    output_entry_id uuid UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    state_id smallint NOT NULL DEFAULT 1 REFERENCES hangar.turn_state (id) ON DELETE RESTRICT,
    model text NOT NULL,
    effort text NOT NULL,
    attempted_at timestamptz,
    started_at timestamptz,
    completed_at timestamptz,
    provider_turn_ref text,
    stop_reason text,
    usage jsonb CHECK (usage IS NULL OR jsonb_typeof(usage) = 'object'),
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (started_at IS NULL OR attempted_at IS NOT NULL),
    CHECK (state_id <> 2 OR started_at IS NOT NULL),
    CHECK (state_id <> 3 OR (completed_at IS NOT NULL AND output_entry_id IS NOT NULL))
);


CREATE UNIQUE INDEX thread_turn_active_idx
    ON hangar.thread_turn (instance_id) WHERE state_id IN (1, 2, 4);


CREATE INDEX thread_turn_instance_time_idx
    ON hangar.thread_turn (instance_id, completed_at DESC, id);


CREATE INDEX thread_turn_usage_time_idx ON hangar.thread_turn (completed_at, instance_id);


CREATE FUNCTION hangar.preserve_turn_input() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.request_id, NEW.request_fingerprint, NEW.instance_id, NEW.input_entry_id, NEW.model, NEW.effort, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.request_id, OLD.request_fingerprint, OLD.instance_id, OLD.input_entry_id, OLD.model, OLD.effort, OLD.created_at)
       OR (OLD.attempted_at IS NOT NULL AND NEW.attempted_at IS DISTINCT FROM OLD.attempted_at)
       OR (OLD.started_at IS NOT NULL AND NEW.started_at IS DISTINCT FROM OLD.started_at)
       OR (OLD.state_id IN (3, 5) AND ROW(NEW.state_id, NEW.output_entry_id, NEW.completed_at,
                NEW.provider_turn_ref, NEW.stop_reason, NEW.usage, NEW.error_code)
           IS DISTINCT FROM ROW(OLD.state_id, OLD.output_entry_id, OLD.completed_at,
                OLD.provider_turn_ref, OLD.stop_reason, OLD.usage, OLD.error_code)) THEN
        RAISE EXCEPTION 'Turn identity, execution evidence and final outcome are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER thread_turn_input_immutable
    BEFORE UPDATE ON hangar.thread_turn
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_turn_input();


CREATE TRIGGER thread_turn_no_delete
    BEFORE DELETE ON hangar.thread_turn
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (14);
