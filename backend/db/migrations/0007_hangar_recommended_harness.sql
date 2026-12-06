-- Preserve the template's recommended profile with its immutable revision

ALTER TABLE hangar.agent_template_revision
    ADD COLUMN recommended_harness_id uuid
        REFERENCES hangar.harness_profile (id) ON DELETE RESTRICT;


INSERT INTO hangar.schema_revision (revision) VALUES (6);
