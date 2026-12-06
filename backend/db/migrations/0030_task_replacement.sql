-- An immutable successor reservation becomes eligible only after its predecessor stops

CREATE TABLE formation.task_replacement (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    old_task_id uuid NOT NULL UNIQUE REFERENCES formation.task (id) ON DELETE RESTRICT,
    successor_task_id uuid NOT NULL UNIQUE REFERENCES formation.task (id) ON DELETE RESTRICT,
    successor_dispatch_id uuid NOT NULL,
    stop_id uuid NOT NULL,
    authorized_by_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    reason text NOT NULL CHECK (length(btrim(reason)) > 0),
    activated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (old_task_id, stop_id)
        REFERENCES formation.task_stop (task_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (successor_task_id, successor_dispatch_id)
        REFERENCES formation.dispatch (task_id, id) ON DELETE RESTRICT,
    CHECK (old_task_id <> successor_task_id)
);


CREATE INDEX task_replacement_held_idx ON formation.task_replacement (stop_id)
    WHERE activated_at IS NULL;


CREATE FUNCTION formation.preserve_task_replacement() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.old_task_id, NEW.successor_task_id, NEW.successor_dispatch_id,
            NEW.stop_id, NEW.authorized_by_id, NEW.reason, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.old_task_id, OLD.successor_task_id, OLD.successor_dispatch_id,
            OLD.stop_id, OLD.authorized_by_id, OLD.reason, OLD.created_at)
       OR (OLD.activated_at IS NOT NULL AND NEW.activated_at IS DISTINCT FROM OLD.activated_at) THEN
        RAISE EXCEPTION 'Successor reservation and activation are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_replacement_immutable BEFORE UPDATE ON formation.task_replacement
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_task_replacement();


CREATE TRIGGER task_replacement_no_delete BEFORE DELETE ON formation.task_replacement
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (15);
