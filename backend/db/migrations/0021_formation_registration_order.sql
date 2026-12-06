-- A newer snapshot supersedes partial older snapshots on the same connection

ALTER TABLE formation.runtime_node ADD COLUMN pending_registration_id uuid;


INSERT INTO formation.schema_revision (revision) VALUES (7);
