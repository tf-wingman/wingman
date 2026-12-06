-- Hangar records accepted input and its pending delivery in one transaction

CREATE TABLE hangar.task_delivery_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.task_delivery_state (id, code) VALUES
    (1, 'accepted'), (2, 'started'), (3, 'delivered'), (4, 'uncertain'), (5, 'rejected');


CREATE TABLE hangar.task_delivery (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    dispatch_id uuid NOT NULL UNIQUE,
    instance_id uuid NOT NULL,
    node_id uuid NOT NULL,
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    source_entry_id uuid NOT NULL,
    source_sequence bigint NOT NULL CHECK (source_sequence > 0),
    operation text NOT NULL CHECK (operation IN ('start', 'update', 'resume', 'notice')),
    request_fingerprint text NOT NULL,
    body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
    input_entry_id uuid UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.task_delivery_state (id) ON DELETE RESTRICT,
    attempted_at timestamptz,
    confirmed_at timestamptz,
    provider_turn_ref text,
    reason text,
    resolved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (instance_id, node_id) REFERENCES hangar.agent_instance (id, node_id) ON DELETE RESTRICT,
    CHECK (state_id = 5 OR input_entry_id IS NOT NULL),
    CHECK (state_id NOT IN (2, 3) OR (attempted_at IS NOT NULL AND confirmed_at IS NOT NULL))
);


CREATE INDEX task_delivery_pending_idx ON hangar.task_delivery (node_id, created_at, id)
    WHERE resolved_at IS NULL;


CREATE FUNCTION hangar.preserve_task_delivery() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.dispatch_id, NEW.instance_id, NEW.node_id, NEW.task_id, NEW.source_entry_id,
            NEW.source_sequence, NEW.operation, NEW.request_fingerprint, NEW.body, NEW.input_entry_id, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.dispatch_id, OLD.instance_id, OLD.node_id, OLD.task_id, OLD.source_entry_id,
            OLD.source_sequence, OLD.operation, OLD.request_fingerprint, OLD.body, OLD.input_entry_id, OLD.created_at)
       OR (OLD.attempted_at IS NOT NULL AND NEW.attempted_at IS DISTINCT FROM OLD.attempted_at)
       OR (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at) THEN
        RAISE EXCEPTION 'Accepted dispatch identity, input and first effect evidence are immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_delivery_input_immutable BEFORE UPDATE ON hangar.task_delivery
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_task_delivery();


CREATE TRIGGER task_delivery_no_delete BEFORE DELETE ON hangar.task_delivery
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE OR REPLACE VIEW formation.worker_assignment AS
    SELECT b.agent_id, b.task_id, b.node_id, r.code AS role, t.status_id,
        t.active_dispatch_id, d.body AS active_dispatch_body
    FROM formation.worker_binding b JOIN formation.task_role a
        ON a.task_id = b.task_id AND a.worker_binding_id = b.id
    JOIN formation.worker_role r ON r.id = a.role_id
    JOIN formation.task t ON t.id = b.task_id
    LEFT JOIN formation.dispatch d ON d.id = t.active_dispatch_id;


INSERT INTO hangar.schema_revision (revision) VALUES (17);


INSERT INTO formation.schema_revision (revision) VALUES (8);
