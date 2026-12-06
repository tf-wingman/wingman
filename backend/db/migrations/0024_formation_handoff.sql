-- A tested Task freezes its requirements and records the exact current review chain

ALTER TABLE formation.task
    ADD COLUMN frozen_scope_entry_id uuid,
    ADD COLUMN frozen_scope jsonb CHECK (frozen_scope IS NULL OR jsonb_typeof(frozen_scope) = 'object'),
    ADD COLUMN current_submission_id uuid,
    ADD COLUMN current_findings_id uuid,
    ADD COLUMN current_fix_id uuid,
    ADD CONSTRAINT task_frozen_scope_pair CHECK ((frozen_scope_entry_id IS NULL) = (frozen_scope IS NULL)),
    ADD CONSTRAINT task_frozen_scope_entry_fk FOREIGN KEY (id, frozen_scope_entry_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    ADD CONSTRAINT task_current_submission_fk FOREIGN KEY (id, current_submission_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    ADD CONSTRAINT task_current_findings_fk FOREIGN KEY (id, current_findings_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    ADD CONSTRAINT task_current_fix_fk FOREIGN KEY (id, current_fix_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT;


CREATE OR REPLACE FUNCTION formation.preserve_task_identity() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.project_id, NEW.creator_id, NEW.testing_required, NEW.original_payload, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.project_id, OLD.creator_id, OLD.testing_required, OLD.original_payload, OLD.created_at)
       OR (OLD.status_id IN (9, 10, 11, 13) AND NEW.status_id <> OLD.status_id)
       OR (OLD.frozen_scope_entry_id IS NOT NULL AND
            ROW(NEW.frozen_scope_entry_id, NEW.frozen_scope, NEW.effective_payload)
            IS DISTINCT FROM ROW(OLD.frozen_scope_entry_id, OLD.frozen_scope, OLD.effective_payload)) THEN
        RAISE EXCEPTION 'Task identity, frozen requirements and terminal status are immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


INSERT INTO formation.schema_revision (revision) VALUES (9);
