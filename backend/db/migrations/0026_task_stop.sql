-- Stop requests and confirmations are separate durable facts in each service

CREATE TABLE formation.stop_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.stop_state (id, code) VALUES
    (1, 'pending'), (2, 'confirmed'), (3, 'uncertain');


CREATE TABLE formation.task_stop (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    entry_id uuid NOT NULL UNIQUE,
    prior_status_id smallint NOT NULL REFERENCES formation.task_status (id) ON DELETE RESTRICT,
    prior_dispatch_id uuid,
    agent_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    node_id uuid REFERENCES hangar.node (id) ON DELETE RESTRICT,
    body jsonb CHECK (body IS NULL OR jsonb_typeof(body) = 'object'),
    state_id smallint NOT NULL REFERENCES formation.stop_state (id) ON DELETE RESTRICT,
    requested_at timestamptz NOT NULL,
    cutoff_at timestamptz NOT NULL,
    stopped_at timestamptz,
    first_sent_at timestamptz,
    last_sent_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_id, id),
    FOREIGN KEY (task_id, entry_id) REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (task_id, prior_dispatch_id) REFERENCES formation.dispatch (task_id, id) ON DELETE RESTRICT,
    CHECK (prior_status_id IN (1, 2, 3, 4, 5, 6, 7, 8)),
    CHECK ((agent_id IS NULL) = (node_id IS NULL)),
    CHECK ((state_id = 2) = (stopped_at IS NOT NULL)),
    CHECK (cutoff_at = requested_at + interval '12 hours')
);


CREATE INDEX task_stop_pending_idx ON formation.task_stop (node_id, requested_at, id)
    WHERE state_id <> 2;


CREATE FUNCTION formation.preserve_stop_request() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.task_id, NEW.entry_id, NEW.prior_status_id, NEW.prior_dispatch_id,
            NEW.agent_id, NEW.node_id, NEW.body, NEW.requested_at, NEW.cutoff_at, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.task_id, OLD.entry_id, OLD.prior_status_id, OLD.prior_dispatch_id,
            OLD.agent_id, OLD.node_id, OLD.body, OLD.requested_at, OLD.cutoff_at, OLD.created_at)
       OR (OLD.first_sent_at IS NOT NULL AND NEW.first_sent_at IS DISTINCT FROM OLD.first_sent_at)
       OR (OLD.state_id = 2 AND ROW(NEW.state_id, NEW.stopped_at)
            IS DISTINCT FROM ROW(OLD.state_id, OLD.stopped_at)) THEN
        RAISE EXCEPTION 'Stop request, cutoff and confirmation are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_stop_request_immutable BEFORE UPDATE ON formation.task_stop
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_stop_request();


CREATE TRIGGER task_stop_no_delete BEFORE DELETE ON formation.task_stop
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


ALTER TABLE formation.task
    ADD COLUMN current_stop_id uuid,
    ADD CONSTRAINT task_current_stop_fk FOREIGN KEY (id, current_stop_id)
        REFERENCES formation.task_stop (task_id, id) ON DELETE RESTRICT,
    ADD CONSTRAINT task_stopped_has_request CHECK (status_id <> 12 OR current_stop_id IS NOT NULL);


CREATE VIEW formation.worker_stop AS
    SELECT id, task_id, agent_id, node_id, body FROM formation.task_stop WHERE body IS NOT NULL;


INSERT INTO formation.schema_revision (revision) VALUES (11);



CREATE TABLE hangar.stop_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.stop_state (id, code) VALUES
    (1, 'pending'), (2, 'confirmed'), (3, 'uncertain');


CREATE TABLE hangar.task_stop_fence (
    id uuid PRIMARY KEY,
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    instance_id uuid NOT NULL,
    node_id uuid NOT NULL,
    target_start_dispatch_id uuid NOT NULL,
    request_fingerprint text NOT NULL,
    body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
    state_id smallint NOT NULL DEFAULT 1 REFERENCES hangar.stop_state (id) ON DELETE RESTRICT,
    stopped_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (instance_id, node_id) REFERENCES hangar.agent_instance (id, node_id) ON DELETE RESTRICT,
    CHECK ((state_id = 2) = (stopped_at IS NOT NULL))
);


CREATE INDEX task_stop_fence_target_idx ON hangar.task_stop_fence (target_start_dispatch_id);


CREATE INDEX task_stop_fence_pending_idx ON hangar.task_stop_fence (node_id, created_at, id)
    WHERE state_id <> 2;


CREATE FUNCTION hangar.preserve_stop_fence() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.task_id, NEW.instance_id, NEW.node_id, NEW.target_start_dispatch_id,
            NEW.request_fingerprint, NEW.body, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.task_id, OLD.instance_id, OLD.node_id, OLD.target_start_dispatch_id,
            OLD.request_fingerprint, OLD.body, OLD.created_at)
       OR (OLD.state_id = 2 AND ROW(NEW.state_id, NEW.stopped_at)
            IS DISTINCT FROM ROW(OLD.state_id, OLD.stopped_at)) THEN
        RAISE EXCEPTION 'Stop fence identity and confirmation are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_stop_fence_immutable BEFORE UPDATE ON hangar.task_stop_fence
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_stop_fence();


CREATE TRIGGER task_stop_fence_no_delete BEFORE DELETE ON hangar.task_stop_fence
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (19);
