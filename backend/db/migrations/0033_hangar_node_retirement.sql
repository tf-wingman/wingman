-- Hangar persists removal intent before contacting Formation, including reconciliation state

CREATE TABLE hangar.node_retirement_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.node_retirement_state (id, code) VALUES
    (1, 'preparing'), (2, 'releasing'), (3, 'blocked'),
    (4, 'local_committed'), (5, 'complete');


CREATE TABLE hangar.node_retirement (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    operation_receipt_id uuid NOT NULL UNIQUE
        REFERENCES hangar.operation_receipt (id) ON DELETE RESTRICT,
    membership_revision bigint NOT NULL CHECK (membership_revision > 0),
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.node_retirement_state (id) ON DELETE RESTRICT,
    retired_coordinator_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    committed_revision bigint,
    committed_at timestamptz,
    failure_status smallint CHECK (failure_status IN (409, 412)),
    failure_body jsonb CHECK (failure_body IS NULL OR jsonb_typeof(failure_body) = 'object'),
    last_attempt_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (node_id, id),
    CHECK ((state_id IN (2, 3)) = (failure_body IS NOT NULL)),
    CHECK ((failure_body IS NULL) = (failure_status IS NULL)),
    CHECK ((state_id IN (4, 5)) = (committed_at IS NOT NULL)),
    CHECK ((committed_at IS NULL) = (committed_revision IS NULL)),
    CHECK (committed_revision IS NULL OR committed_revision = membership_revision + 1)
);


CREATE UNIQUE INDEX node_retirement_pending_node_idx ON hangar.node_retirement (node_id)
    WHERE state_id IN (1, 2, 4);


CREATE INDEX node_retirement_recovery_idx ON hangar.node_retirement (last_attempt_at, created_at, id)
    WHERE state_id IN (1, 2, 4);


ALTER TABLE hangar.node ADD CONSTRAINT node_removal_operation_fk
    FOREIGN KEY (id, removal_operation_id) REFERENCES hangar.node_retirement (node_id, id)
    DEFERRABLE INITIALLY DEFERRED;


CREATE FUNCTION hangar.preserve_node_retirement() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.node_id, NEW.operation_receipt_id, NEW.membership_revision, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.node_id, OLD.operation_receipt_id, OLD.membership_revision, OLD.created_at)
       OR (OLD.state_id IN (3, 5) AND NEW IS DISTINCT FROM OLD)
       OR (OLD.state_id = 1 AND NEW.state_id NOT IN (1, 2, 4))
       OR (OLD.state_id = 2 AND NEW.state_id NOT IN (2, 3))
       OR (OLD.state_id = 4 AND NEW.state_id NOT IN (4, 5))
       OR (OLD.committed_at IS NOT NULL AND ROW(NEW.committed_at, NEW.committed_revision, NEW.retired_coordinator_id)
            IS DISTINCT FROM ROW(OLD.committed_at, OLD.committed_revision, OLD.retired_coordinator_id))
       OR (OLD.failure_body IS NOT NULL AND ROW(NEW.failure_status, NEW.failure_body)
            IS DISTINCT FROM ROW(OLD.failure_status, OLD.failure_body)) THEN
        RAISE EXCEPTION 'Node removal identity and recorded outcome are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER node_retirement_immutable BEFORE UPDATE ON hangar.node_retirement
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_node_retirement();


CREATE TRIGGER node_retirement_no_delete BEFORE DELETE ON hangar.node_retirement
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (21);
