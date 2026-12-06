-- A worker pause preserves the original phase and its immutable history entry

ALTER TABLE formation.task
    ADD COLUMN paused_status_id smallint REFERENCES formation.task_status (id) ON DELETE RESTRICT,
    ADD COLUMN pause_entry_id uuid,
    ADD CONSTRAINT task_pause_pair CHECK ((paused_status_id IS NULL) = (pause_entry_id IS NULL)),
    ADD CONSTRAINT task_pause_phase CHECK (paused_status_id IS NULL OR paused_status_id IN (2, 4, 6)),
    ADD CONSTRAINT task_paused_has_reason CHECK (status_id <> 8 OR pause_entry_id IS NOT NULL),
    ADD CONSTRAINT task_pause_entry_fk FOREIGN KEY (id, pause_entry_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT;


INSERT INTO formation.schema_revision (revision) VALUES (10);
