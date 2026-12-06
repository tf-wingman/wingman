-- Native outcomes queue their exact Formation request with the Conversation entry

CREATE TABLE hangar.task_outcome_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.task_outcome_state (id, code) VALUES
    (1, 'pending'), (2, 'accepted'), (3, 'held');


CREATE TABLE hangar.task_outcome (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_entry_id uuid NOT NULL UNIQUE
        REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    dispatch_id uuid NOT NULL REFERENCES hangar.task_delivery (dispatch_id) ON DELETE RESTRICT,
    operation_key text NOT NULL UNIQUE,
    body jsonb CHECK (body IS NULL OR jsonb_typeof(body) = 'object'),
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.task_outcome_state (id) ON DELETE RESTRICT,
    error_code text,
    attempted_at timestamptz,
    last_attempt_at timestamptz,
    accepted_at timestamptz,
    formation_entry_id uuid,
    response_status smallint,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (state_id = 3 OR body IS NOT NULL),
    CHECK ((state_id = 2) = (accepted_at IS NOT NULL)),
    CHECK ((state_id = 2) = (formation_entry_id IS NOT NULL))
);


CREATE INDEX task_outcome_pending_idx ON hangar.task_outcome (dispatch_id, last_attempt_at, id)
    WHERE state_id = 1;


CREATE FUNCTION hangar.preserve_task_outcome() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.conversation_entry_id, NEW.task_id, NEW.dispatch_id, NEW.operation_key, NEW.body, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.conversation_entry_id, OLD.task_id, OLD.dispatch_id, OLD.operation_key, OLD.body, OLD.created_at)
       OR (OLD.attempted_at IS NOT NULL AND NEW.attempted_at IS DISTINCT FROM OLD.attempted_at)
       OR (OLD.state_id = 2 AND ROW(NEW.state_id, NEW.accepted_at, NEW.formation_entry_id,
                NEW.response_status, NEW.response_body)
           IS DISTINCT FROM ROW(OLD.state_id, OLD.accepted_at, OLD.formation_entry_id,
                OLD.response_status, OLD.response_body)) THEN
        RAISE EXCEPTION 'Task outcome identity, request and accepted result are immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_outcome_request_immutable BEFORE UPDATE ON hangar.task_outcome
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_task_outcome();


CREATE TRIGGER task_outcome_no_delete BEFORE DELETE ON hangar.task_outcome
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (18);
