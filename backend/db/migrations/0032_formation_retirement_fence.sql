-- Formation retains retirement fences independently of Hangar's membership transaction

CREATE TABLE formation.retirement_fence_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.retirement_fence_state (id, code) VALUES
    (1, 'fenced'), (2, 'released'), (3, 'committed');


CREATE TABLE formation.retirement_fence (
    id uuid PRIMARY KEY,
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    membership_revision bigint NOT NULL CHECK (membership_revision > 0),
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES formation.retirement_fence_state (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE UNIQUE INDEX retirement_fence_active_node_idx ON formation.retirement_fence (node_id)
    WHERE state_id = 1;


CREATE INDEX worker_binding_node_idx ON formation.worker_binding (node_id, task_id);


CREATE FUNCTION formation.preserve_retirement_fence() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.node_id, NEW.membership_revision, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.node_id, OLD.membership_revision, OLD.created_at)
       OR (OLD.state_id IN (2, 3) AND NEW.state_id <> OLD.state_id) THEN
        RAISE EXCEPTION 'Retirement fence identity and final state are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER retirement_fence_immutable BEFORE UPDATE ON formation.retirement_fence
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_retirement_fence();


CREATE TRIGGER retirement_fence_no_delete BEFORE DELETE ON formation.retirement_fence
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (16);
