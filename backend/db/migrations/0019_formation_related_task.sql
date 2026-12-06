-- Related work is a metadata link, not a scheduling dependency

CREATE TABLE formation.related_task_in_task (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    related_task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    position integer NOT NULL CHECK (position >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_id, related_task_id),
    UNIQUE (task_id, position),
    CHECK (task_id <> related_task_id)
);


CREATE TRIGGER related_task_in_task_immutable BEFORE UPDATE OR DELETE ON formation.related_task_in_task
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (5);
