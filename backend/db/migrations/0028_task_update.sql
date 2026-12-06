-- Scope amendments are history metadata; steering targets one immutable start dispatch

ALTER TABLE formation.task_entry
    ADD COLUMN amendment jsonb CHECK (amendment IS NULL OR jsonb_typeof(amendment) = 'object'),
    ADD CONSTRAINT task_entry_amendment_kind CHECK ((kind_id = 16) = (amendment IS NOT NULL));


CREATE TABLE formation.file_in_scope_amendment (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_entry_id uuid NOT NULL REFERENCES formation.task_entry (id) ON DELETE RESTRICT,
    hash text NOT NULL REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 1024),
    position integer NOT NULL CHECK (position >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_entry_id, position)
);


CREATE INDEX file_in_scope_amendment_hash_idx ON formation.file_in_scope_amendment (hash);


CREATE TRIGGER file_in_scope_amendment_immutable
    BEFORE UPDATE OR DELETE ON formation.file_in_scope_amendment
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


ALTER TABLE formation.dispatch
    ADD COLUMN operation text GENERATED ALWAYS AS (body->>'operation') STORED NOT NULL,
    ADD COLUMN target_start_dispatch_id uuid GENERATED ALWAYS AS (
        CASE WHEN body->>'operation' = 'update' THEN (body->>'target_start_dispatch_id')::uuid END
    ) STORED,
    ADD CONSTRAINT dispatch_operation CHECK (operation IN ('start', 'update', 'resume')),
    ADD CONSTRAINT dispatch_update_target CHECK ((operation = 'update') = (target_start_dispatch_id IS NOT NULL)),
    ADD CONSTRAINT dispatch_update_same_task FOREIGN KEY (task_id, target_start_dispatch_id)
        REFERENCES formation.dispatch (task_id, id) ON DELETE RESTRICT;


CREATE INDEX dispatch_target_idx ON formation.dispatch (target_start_dispatch_id, source_entry_id)
    WHERE operation = 'update';


INSERT INTO formation.schema_revision (revision) VALUES (13);
