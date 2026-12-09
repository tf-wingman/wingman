CREATE TABLE formation.project_request (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    project_id uuid NOT NULL REFERENCES formation.project (id) ON DELETE RESTRICT,
    manager_id uuid NOT NULL,
    node_id uuid NOT NULL,
    body jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX project_request_manager_idx
    ON formation.project_request (manager_id, created_at, id);


CREATE TRIGGER project_request_immutable
    BEFORE UPDATE OR DELETE ON formation.project_request
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE VIEW formation.manager_request AS
    SELECT id, project_id, manager_id, node_id, body, created_at
    FROM formation.project_request;


CREATE VIEW hangar.project_request_turn AS
    SELECT t.request_id, t.instance_id, t.input_entry_id, t.output_entry_id,
        s.code AS state, t.error_code, t.stop_reason, e.conversation_id
    FROM hangar.thread_turn t JOIN hangar.conversation_entry e ON e.id = t.input_entry_id
    JOIN hangar.turn_state s ON s.id = t.state_id
    WHERE e.task_id IS NULL AND e.dispatch_id = t.request_id;


ALTER TABLE formation.task ADD COLUMN project_request_id uuid
    REFERENCES formation.project_request (id) ON DELETE RESTRICT;


CREATE INDEX task_project_request_idx ON formation.task (project_request_id)
    WHERE project_request_id IS NOT NULL;


INSERT INTO formation.schema_revision (revision) VALUES (21);
