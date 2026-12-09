ALTER TABLE hangar.conversation_entry
    ADD COLUMN commander_text text,
    ADD CHECK (commander_text IS NULL OR
        (kind_id = 1 AND actor_kind_id = 1 AND source_message_id IS NULL AND task_id IS NULL));


INSERT INTO hangar.schema_revision (revision) VALUES (29);
