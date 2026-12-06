-- Versioned executable harness profiles

CREATE TABLE hangar.harness_profile (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    origin_id smallint NOT NULL REFERENCES hangar.definition_origin (id) ON DELETE RESTRICT,
    source_id uuid,
    source_revision bigint,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CHECK ((source_id IS NULL) = (source_revision IS NULL)),
    CHECK (source_id IS DISTINCT FROM id)
);


CREATE UNIQUE INDEX harness_profile_active_name_idx
    ON hangar.harness_profile (lower(name)) WHERE deleted_at IS NULL;


CREATE TABLE hangar.harness_profile_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    harness_id uuid NOT NULL REFERENCES hangar.harness_profile (id) ON DELETE RESTRICT,
    revision bigint NOT NULL CHECK (revision > 0),
    name text NOT NULL,
    description text NOT NULL,
    connector_id smallint NOT NULL REFERENCES hangar.coding_tool (id) ON DELETE RESTRICT,
    instructions text NOT NULL,
    default_model text NOT NULL,
    default_effort text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (harness_id, revision),
    UNIQUE (harness_id, revision, name)
);


ALTER TABLE hangar.harness_profile ADD CONSTRAINT harness_profile_current_revision_fk
    FOREIGN KEY (id, revision, name)
    REFERENCES hangar.harness_profile_revision (harness_id, revision, name)
    DEFERRABLE INITIALLY DEFERRED;


ALTER TABLE hangar.harness_profile ADD CONSTRAINT harness_profile_source_revision_fk
    FOREIGN KEY (source_id, source_revision)
    REFERENCES hangar.harness_profile_revision (harness_id, revision) ON DELETE RESTRICT;


CREATE TABLE hangar.template_in_harness_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    template_id uuid NOT NULL REFERENCES hangar.agent_template (id) ON DELETE RESTRICT,
    harness_revision_id uuid NOT NULL
        REFERENCES hangar.harness_profile_revision (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (harness_revision_id, template_id)
);


CREATE INDEX template_in_harness_revision_template_idx
    ON hangar.template_in_harness_revision (template_id, harness_revision_id);


CREATE TRIGGER harness_profile_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.harness_profile_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TRIGGER template_in_harness_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.template_in_harness_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (5);
