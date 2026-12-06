-- Versioned agent templates

CREATE TABLE hangar.agent_template (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    code text NOT NULL UNIQUE,
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    origin_id smallint NOT NULL REFERENCES hangar.definition_origin (id) ON DELETE RESTRICT,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz
);


CREATE UNIQUE INDEX agent_template_active_name_idx
    ON hangar.agent_template (lower(name)) WHERE deleted_at IS NULL;


CREATE TABLE hangar.agent_template_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    template_id uuid NOT NULL REFERENCES hangar.agent_template (id) ON DELETE RESTRICT,
    revision bigint NOT NULL CHECK (revision > 0),
    name text NOT NULL,
    instructions text NOT NULL CHECK (length(btrim(instructions)) > 0),
    default_model text NOT NULL,
    default_effort text NOT NULL,
    skill_setup jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(skill_setup) = 'array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (template_id, revision),
    UNIQUE (template_id, revision, name)
);


ALTER TABLE hangar.agent_template ADD CONSTRAINT agent_template_current_revision_fk
    FOREIGN KEY (id, revision, name)
    REFERENCES hangar.agent_template_revision (template_id, revision, name)
    DEFERRABLE INITIALLY DEFERRED;


CREATE TABLE hangar.template_in_base_group (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    template_revision_id uuid NOT NULL
        REFERENCES hangar.agent_template_revision (id) ON DELETE RESTRICT,
    base_group_id smallint NOT NULL REFERENCES hangar.base_group (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (template_revision_id, base_group_id)
);


CREATE INDEX template_in_base_group_group_idx
    ON hangar.template_in_base_group (base_group_id, template_revision_id);


CREATE FUNCTION hangar.reject_immutable_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Immutable Hangar history cannot be changed' USING ERRCODE = '23514';
END;
$$;


CREATE TRIGGER agent_template_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.agent_template_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TRIGGER template_in_base_group_immutable
    BEFORE UPDATE OR DELETE ON hangar.template_in_base_group
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (3);
