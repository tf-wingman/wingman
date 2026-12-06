-- Versioned group definitions

CREATE TABLE hangar.agent_group (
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


CREATE UNIQUE INDEX agent_group_active_name_idx
    ON hangar.agent_group (lower(name)) WHERE deleted_at IS NULL;


CREATE TABLE hangar.agent_group_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    group_id uuid NOT NULL REFERENCES hangar.agent_group (id) ON DELETE RESTRICT,
    revision bigint NOT NULL CHECK (revision > 0),
    name text NOT NULL,
    description text NOT NULL,
    base_group_id smallint NOT NULL REFERENCES hangar.base_group (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (group_id, revision),
    UNIQUE (group_id, revision, name)
);


ALTER TABLE hangar.agent_group ADD CONSTRAINT agent_group_current_revision_fk
    FOREIGN KEY (id, revision, name)
    REFERENCES hangar.agent_group_revision (group_id, revision, name)
    DEFERRABLE INITIALLY DEFERRED;


ALTER TABLE hangar.agent_group ADD CONSTRAINT agent_group_source_revision_fk
    FOREIGN KEY (source_id, source_revision)
    REFERENCES hangar.agent_group_revision (group_id, revision) ON DELETE RESTRICT;


CREATE TABLE hangar.template_in_group_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    template_id uuid NOT NULL REFERENCES hangar.agent_template (id) ON DELETE RESTRICT,
    group_revision_id uuid NOT NULL REFERENCES hangar.agent_group_revision (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (group_revision_id, template_id)
);


CREATE INDEX template_in_group_revision_template_idx
    ON hangar.template_in_group_revision (template_id, group_revision_id);


CREATE TRIGGER agent_group_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.agent_group_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TRIGGER template_in_group_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.template_in_group_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (4);
