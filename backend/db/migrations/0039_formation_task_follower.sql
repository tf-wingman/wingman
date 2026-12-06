-- Subscription periods retain which newly appended Task entries an agent followed

CREATE TABLE formation.task_follower (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    agent_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    after_sequence bigint NOT NULL CHECK (after_sequence >= 1),
    through_sequence bigint,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CHECK ((deleted_at IS NULL) = (through_sequence IS NULL)),
    CHECK (through_sequence IS NULL OR through_sequence >= after_sequence),
    UNIQUE (task_id, id)
);


CREATE UNIQUE INDEX task_follower_active_idx ON formation.task_follower (task_id, agent_id)
    WHERE deleted_at IS NULL;


CREATE INDEX task_follower_agent_idx ON formation.task_follower (agent_id, task_id)
    WHERE deleted_at IS NULL;


CREATE FUNCTION formation.preserve_task_follower() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND (
        ROW(NEW.id, NEW.task_id, NEW.agent_id, NEW.after_sequence, NEW.created_at)
        IS DISTINCT FROM ROW(OLD.id, OLD.task_id, OLD.agent_id, OLD.after_sequence, OLD.created_at)
        OR (OLD.deleted_at IS NOT NULL AND ROW(NEW.through_sequence, NEW.deleted_at)
            IS DISTINCT FROM ROW(OLD.through_sequence, OLD.deleted_at))
    ) THEN
        RAISE EXCEPTION 'A subscription period retains its Task, agent and accepted sequence range'
            USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM hangar.formation_instance a
               WHERE a.id = NEW.agent_id AND a.base_group_id = 4)
       AND NOT EXISTS (SELECT 1 FROM formation.worker_binding b
                       WHERE b.agent_id = NEW.agent_id AND b.task_id = NEW.task_id) THEN
        RAISE EXCEPTION 'A Drone follows only its lifetime Task' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_follower_period BEFORE INSERT OR UPDATE ON formation.task_follower
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_task_follower();


CREATE TRIGGER task_follower_no_delete BEFORE DELETE ON formation.task_follower
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (19);
